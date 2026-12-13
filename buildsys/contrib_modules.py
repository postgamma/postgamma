"""Describe PostgreSQL contrib modules for native and Wasm static linking."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from package_static_sdk import atomic_write


CONTRIB = ("pg_trgm", "hstore", "btree_gist", "citext", "unaccent", "pg_stat_statements")
STATIC_EXTENSIONS = (*CONTRIB, "pg_hint_plan")


def sql_symbols(source, name):
    pattern = re.compile(
        r"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+(\w+)\s*\([^;]*?"
        r"\bAS\s+'MODULE_PATHNAME'(?:\s*,\s*'(\w+)')?[^;]*;", re.I | re.S
    )
    entries = {match[2] or match[1] for path in source.glob("*.sql")
               for match in pattern.finditer(path.read_text())}
    if not entries and name != "pg_hint_plan":
        raise ValueError(f"No C function declarations in {source}")
    symbols = {"Pg_magic_func", *entries, *("pg_finfo_" + symbol for symbol in entries)}
    if name in ("pg_trgm", "pg_stat_statements", "pg_hint_plan"):
        symbols.add("_PG_init")
    return symbols


def static_manifest(root, selected):
    base = root / "manifests/extensions"
    document = json.loads((base / "embedded-static.json").read_text())
    contracts = json.loads((base / "contrib.json").read_text())
    for name in selected:
        if name == "timescaledb":
            from timescaledb import modules
            document["modules"].extend(modules(root, document["postgresql_major"], contracts["capabilities"]))
            continue
        source = root / ("third_party" if name == "pg_hint_plan" else "postgres/contrib") / name
        control = source / (name + ".control")
        version = re.search(r"^default_version\s*=\s*'([^']+)'", control.read_text(), re.M)[1]
        symbols = sorted(sql_symbols(source, name))
        inputs = sorted([control, *source.glob("*.sql")])
        if name == "unaccent":
            inputs.append(source / "unaccent.rules")
        # Freeze the exported SQL/C interface and the installed file names
        # independently of the SQL parser and the directory being packaged.
        interface = "\n".join([*symbols, *(p.name for p in inputs)]) + "\n"
        contract = contracts["modules"][name]
        if version != contract["version"] or hashlib.sha256(interface.encode()).hexdigest() != contract["interface_sha256"]:
            raise ValueError(f"PostgreSQL contrib interface changed for {name}")
        resources = []
        for path in inputs:
            kind = {".sql": "sql", ".control": "control", ".rules": "dictionary"}[path.suffix]
            directory = "tsearch_data" if kind == "dictionary" else "extension"
            resources.append({"source": str(path.relative_to(root)), "kind": kind,
                              "logical_path": f"share/{directory}/{path.name}", "required": True})
        capabilities = contracts["capabilities"].copy()
        if name == "pg_stat_statements":
            capabilities.update({"instance-shmem": True, "filesystem-write": True})
        build = {"kind": "postgres-link-output", "link_output_suffix": f"contrib/{name}/{name}.so"}
        if name == "pg_hint_plan":
            build = {"kind": "project-source", "source": "third_party/pg_hint_plan/pg_hint_plan.c"}
            for filename in ("COPYRIGHT", "COPYRIGHT.postgresql"):
                resources.append({"source": str((source / filename).relative_to(root)), "kind": "data",
                                  "logical_path": "share/licenses/pg_hint_plan." + filename, "required": True})
        document["modules"].append({
            "id": name, "logical_name": name, "version": version,
            "postgresql_major": document["postgresql_major"],
            "sdk_contract": False, "sdk_abi_version": 0, "state_policy": None,
            "lifecycle": [], "dependencies": [], "capabilities": capabilities,
            "build": build,
            "resources": resources,
            "symbols": [{"logical_name": sym, "linker_name": f"postgamma_module_{name}_{sym}"}
                        for sym in symbols],
        })
    return document


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", choices=("standard", "pg19"), required=True)
    args = parser.parse_args()
    manifest = static_manifest(args.root, (*STATIC_EXTENSIONS, "timescaledb") if args.profile == "pg19" else ())
    encoded = (json.dumps(manifest, indent=2) + "\n").encode()
    if not args.output.is_file() or args.output.read_bytes() != encoded:
        atomic_write(args.output, encoded)
