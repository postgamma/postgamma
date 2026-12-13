"""Contrib SQL/resources must match the reviewed Wasm state and symbol closure."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'buildsys'))
from contrib_modules import CONTRIB, STATIC_EXTENSIONS, sql_symbols, static_manifest
from filter_compile_database import parse_domain_manifest
from wasm_contrib import EXTENDED, STANDARD, selection
from wasm_toolchain import WasmError
from bundle_embedded_static_modules import validate_manifest


class ContribContractTests(unittest.TestCase):
    def test_selection_is_explicit_and_rejects_unknown_modules(self):
        self.assertEqual(selection('standard'), STANDARD)
        self.assertEqual(selection('hstore,pg_trgm'), ('pg_trgm', 'hstore'))
        self.assertEqual(selection('pg19'), EXTENDED)
        self.assertEqual(selection('none'), ())
        for value in ('pg_trgm,pg_trgm', 'arbitrary', 'pgvector,'):
            with self.assertRaises(WasmError): selection(value)

    def test_all_sql_entries_and_resources_are_registered(self):
        manifest = validate_manifest(static_manifest(ROOT, CONTRIB))
        modules = [m for m in manifest['modules'] if m['id'] in CONTRIB]
        self.assertEqual({m['id'] for m in modules}, set(CONTRIB))
        self.assertEqual(sum(len(m['symbols']) for m in modules), 652)
        for module in modules:
            source = ROOT / 'postgres/contrib' / module['id']
            self.assertEqual({entry['logical_name'] for entry in module['symbols']}, sql_symbols(source, module['id']))
            expected = {str(path.relative_to(ROOT)) for path in source.iterdir() if path.suffix in ('.sql', '.control')}
            if module['id'] == 'unaccent':
                expected.add('postgres/contrib/unaccent/unaccent.rules')
            self.assertEqual({row['source'] for row in module['resources']}, expected)
            self.assertNotIn('process-global-state', module['capabilities'])
        native = json.loads((ROOT / 'manifests/extensions/embedded-static.json').read_text())
        self.assertFalse(set(CONTRIB) & {m['id'] for m in native['modules']})

    def test_optional_modules_and_compilation_domains(self):
        modules = {m['id']: m for m in validate_manifest(static_manifest(ROOT, STATIC_EXTENSIONS))['modules']}
        for name in STATIC_EXTENSIONS:
            domain = parse_domain_manifest(json.loads((ROOT / 'manifests/domains' / (name + '.json')).read_text()))
            self.assertEqual(domain['id'], name.replace('_', '-'))
        timescale = validate_manifest(static_manifest(ROOT, ('timescaledb',)))
        public = {m['id']: m for m in timescale['modules']}
        self.assertEqual(public['timescaledb_versioned']['logical_name'], 'timescaledb-2.32.2')
        self.assertEqual(public['timescaledb_versioned']['dependencies'], ['timescaledb'])
        self.assertIn('background-worker', public['timescaledb']['capabilities'])
        hint = modules['pg_hint_plan']
        self.assertEqual({s['logical_name'] for s in hint['symbols']}, {'Pg_magic_func', '_PG_init'})
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            source.symlink_to(ROOT / 'third_party/pg_hint_plan', target_is_directory=True)
            self.assertEqual(sql_symbols(source, hint['id']), {'Pg_magic_func', '_PG_init'})
        self.assertEqual({r['logical_path'] for r in hint['resources'] if r['kind'] == 'data'},
                         {'share/licenses/pg_hint_plan.COPYRIGHT', 'share/licenses/pg_hint_plan.COPYRIGHT.postgresql'})
        for capability in ('instance-shmem', 'filesystem-write'):
            self.assertIn(capability, modules['pg_stat_statements']['capabilities'])

    def test_trigram_mutable_globals_belong_to_logical_roles(self):
        policy = json.loads((ROOT / 'manifests/ownership/extensions/pg_trgm.json').read_text())
        self.assertEqual({row['id'] for row in policy['decisions']}, {
            'external:similarity_threshold', 'external:word_similarity_threshold',
            'external:strict_word_similarity_threshold', 'external:CMPTRGM'})
        self.assertEqual({row['owner'] for row in policy['decisions']}, {'role'})


if __name__ == '__main__': unittest.main()
