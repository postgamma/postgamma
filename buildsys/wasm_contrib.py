"""Compile PostgreSQL contrib modules through the reviewed role-state pipeline."""
from pathlib import Path
import re
import shlex
import sys

from contrib_modules import STATIC_EXTENSIONS, sql_symbols
from filter_compile_database import select_compile_records
from wasm_generate import ast_cached, tree_hashes
from wasm_toolchain import WasmError, capture, digest, read_json, run, write_json

STANDARD = ('pgvector', 'pg_trgm', 'hstore')
EXTENDED = ('pgvector', *STATIC_EXTENSIONS, 'pgmq', 'timescaledb')


def selection(value):
    if value == 'none': return ()
    names = {'standard': STANDARD, 'pg19': EXTENDED}.get(value, tuple(value.split(',')))
    if len(set(names)) != len(names) or any(name not in EXTENDED for name in names):
        raise WasmError('Unsupported Wasm extension selection')
    return tuple(name for name in EXTENDED if name in names)


def build(builder, module):
    name, root, env = module['id'], builder.root, builder.env
    output = builder.output.parent / name; output.mkdir(parents=True, exist_ok=True)
    current = builder.current / name; current.mkdir()
    domain = root / 'manifests/domains' / (name + '.json')
    from timescaledb import MODULES
    external = name in (*MODULES, 'pg_hint_plan')
    adapter = ['-include', str(root / 'extensions/wasm-contrib/state.h')]
    if external:
        from build_external_module import prepare_sources
        source, flags = prepare_sources(root, output, name, wasm=True)
        adapter.extend(flags)
        if name == 'pg_hint_plan':
            adapter += ['-I' + str(builder.source / 'src/pl/plpgsql/src')]
        else:
            adapter.append('-std=gnu23')
    else:
        source = root / 'postgres/contrib' / name
    sources = [source / path for path in read_json(domain)['translation_unit_files']]
    symbols = {entry['logical_name']: entry['linker_name'] for entry in module['symbols']}
    version = module['version']
    if name not in MODULES:
        if set(symbols) != sql_symbols(source, name):
            raise WasmError('Contrib static symbol manifest differs from SQL: ' + name)
        control = (source / (name + '.control')).read_text()
        if re.search(r"default_version\s*=\s*'([^']+)'", control)[1] != version:
            raise WasmError('Contrib control version changed: ' + name)
    database = output / 'compile-db'
    fragments = current / 'fragments'; fragments.mkdir()
    capture_env = dict(env, EM_COMPILER_WRAPPER=str(root / 'buildsys/wasm_cc_capture.py'), POSTGAMMA_CAPTURE_DIR=str(fragments))
    for path in sources:
        obj = output / 'capture' / path.relative_to(source).with_suffix('.o')
        obj.parent.mkdir(exist_ok=True, parents=True)
        run([builder.emcc, '-std=gnu11', *builder.flags, *adapter, '-I' + str(source),
             '-c', str(path), '-o', str(obj)], builder.log, capture_env, output)
    rows = [read_json(path) for path in sorted(fragments.glob('*.json'))]
    rows, selected = select_compile_records(rows, source, None, read_json(domain))
    if selected['selected_translation_units'] != len(sources): raise WasmError('Incomplete contrib compilation inventory')
    write_json(database / 'compile_commands.json', rows)
    selected_sources = shlex.split(capture([sys.executable, str(root / 'buildsys/list_compile_sources.py'),
        '--database', str(database / 'compile_commands.json'), '--source-root', str(source),
        '--domain-manifest', str(domain), '--selection-report', str(current / 'selection.json')], env))
    if set(selected_sources) != {str(path) for path in sources}: raise WasmError('Incomplete contrib AST selection')
    from wasm_kernel_checks import validate_database
    capture_report = validate_database(database / 'compile_commands.json', root, builder.config.build,
        Path(builder.tools['settings']['LLVM_ROOT']) / 'clang', Path(builder.tools['settings']['CACHE']) / 'sysroot')
    generation = read_json(Path(builder.report['generation_report']))
    catalog = output / 'state.json'
    identity = {'database': digest(database / 'compile_commands.json'), 'sources': tree_hashes(source),
                'adapter': tree_hashes(root / 'extensions/wasm-contrib'),
                'generation': digest(Path(builder.report['generation_report'])), 'tools': generation['host_tools']}
    ast_cached([generation['host_tools']['postgamma-state-inventory']['path'],
        '--source-root=' + str(source), '--definition-domain=' + str(domain),
        '--clang-resource-dir=' + generation['target_resource_directory'], '--output=' + str(catalog),
        '-p=' + str(database), *(str(path) for path in sources)], [catalog], identity, builder.log, env, root)
    policy = root / 'manifests/ownership/extensions' / (name + '.json')
    if name == 'pg_stat_statements':
        # The native server already reviews this module in the PostgreSQL source domain.
        # The standalone Wasm inventory names its source files relative to the extension.
        prefix = 'contrib/pg_stat_statements/'
        native = read_json(root / 'manifests/ownership/backend-state.json')
        decisions = [dict(row, id=row['id'].replace(prefix, '')) for row in native['decisions']
                     if row['id'].startswith('internal:' + prefix)]
        policy = current / 'ownership.json'
        write_json(policy, {'schema_version': 1, 'kind': 'postgamma.extension-state-ownership',
            'extension_id': name, 'accessor': 'postgamma_contrib_role_state_address',
            'upstream': {'repository': 'https://github.com/postgres/postgres',
                         'commit': builder.inputs['postgres_commit'], 'version': version}, 'decisions': decisions})
    command = [sys.executable, str(root / 'buildsys/generate_extension_state_plan.py')]
    for key, value in {'catalog': catalog, 'policy': policy,
        'source-root': source, 'selection': current / 'selection.json',
        'backend-state-policy': builder.directory / 'inventory/backend-policy.json',
        'backend-state-runtime': builder.directory / 'generated/runtime/.postgamma-backend-state-runtime.json',
        'guc-manifest': builder.directory / 'inventory/guc-transform.json',
        'output': current / 'plan.json', 'report': current / 'state.json'}.items():
        command += ['--' + key, str(value)]
    run(command, builder.log, env, root)
    generated = source
    if not external:
        generated = output / 'generated'
        run([sys.executable, str(root / 'buildsys/materialize.py'), '--repository', str(root / 'postgres'),
             '--manifest', str(root / 'manifests/upstream.json'), '--destination', str(generated),
             '--build-root', str(builder.config.build), '--subdirectory', 'contrib/' + name], builder.log, env, root)
    run([sys.executable, str(root / 'buildsys/apply_replacements.py'), '--plan', str(current / 'plan.json'),
         '--tree', str(generated)], builder.log, env, root)
    if name in MODULES:
        from timescaledb import named_locks
        adapter += ['-iquote', str(named_locks(builder.source, output))]
    jobs = [(generated / path.relative_to(source), 'modules/' + name + '/' +
             str(path.relative_to(source).with_suffix('')), ['-DPOSTGAMMA_BACKEND', *adapter, '-I' + str(generated)])
            for path in sources]
    builder.namespace_group(name, jobs, mapping=symbols)
    builder.report[name] = {'postgres_commit': builder.inputs['postgres_commit'],
        'version': version, 'capture': capture_report, 'compile_database_sha256': digest(database / 'compile_commands.json'),
        'catalog_sha256': digest(catalog), 'plan_sha256': digest(current / 'plan.json'),
        'state_report': str(current / 'state.json'), 'state_summary': read_json(current / 'state.json')['summary'],
        'generated': tree_hashes(generated), 'registered_symbols': len(symbols)}
