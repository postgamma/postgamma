"""Prepare pinned external extension sources and build a native relocatable module."""

import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


def prepare_sources(root, work, name, *, wasm=False):
    package = "pg_hint_plan" if name == "pg_hint_plan" else "timescaledb"
    source = work / "source"
    pin = work / "upstream.json"
    policy = root / "manifests/ownership/extensions" / (package + ".json")
    pin.write_text(json.dumps(json.loads(policy.read_text())["upstream"]))
    subprocess.run([sys.executable, root / "buildsys/materialize.py", "--repository",
                    root / "third_party" / package, "--manifest", pin,
                    "--destination", source, "--build-root", work], check=True)
    if package == "pg_hint_plan":
        subprocess.run(["flex", "-o", "query_scan.c", "query_scan.l"], cwd=source, check=True)
        return source, []

    from timescaledb import configure
    subprocess.run(["patch", "-p1", "--fuzz=0", "--batch", "-i", root / "extensions/timescaledb/pg19.patch"],
                   cwd=source, check=True)
    headers = work / "config"
    configure(root, source, headers, wasm=wasm)
    return source, ["-DAPACHE_ONLY", "-DNDEBUG", "-I" + str(source / "src"), "-I" + str(headers)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pg-source", "pg-build", "generated", "inventory", "backend-policy",
                 "runtime", "gucs", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--module", required=True, choices=("pg_hint_plan", "timescaledb", "timescaledb_versioned"))
    parser.add_argument("--cc", required=True)
    parser.add_argument("--cflags", required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    tools = root / "buildsys"
    domain = root / "manifests/domains" / (args.module + ".json")
    policy = root / "manifests/ownership/extensions" / (args.module + ".json")
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        work = Path(directory)
        source, module_flags = prepare_sources(root, work, args.module)
        units = json.loads(domain.read_text())["translation_unit_files"]
        flags = ["-std=gnu11" if args.module == "pg_hint_plan" else "-std=gnu23", *module_flags, "-fPIC", "-D_GNU_SOURCE", "-DEXEC_BACKEND",
                 "-I", args.pg_build / "src/include"]
        originals = [*flags, "-I", args.pg_source / "src/include",
                     "-I", args.pg_source / "src/pl/plpgsql/src"]
        environment = dict(os.environ, POSTGAMMA_REAL_CC=args.cc,
                           POSTGAMMA_CAPTURE_DIR=str(work / "fragments"))
        for unit in units:
            (work / unit).parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([sys.executable, tools / "cc_capture.py", *originals,
                            "-c", source / unit, "-o", work / (unit + ".o")],
                           env=environment, check=True)
        database = work / "compile_commands.json"
        subprocess.run([sys.executable, tools / "merge_compile_db.py", "--fragments",
                        work / "fragments", "--source-root", source, "--output", database],
                       check=True)
        selection = work / "selection.json"
        selected = subprocess.check_output([sys.executable, tools / "list_compile_sources.py",
                                            "--database", database, "--source-root", source,
                                            "--domain-manifest", domain,
                                            "--selection-report", selection], text=True)
        catalog = work / "state.json"
        subprocess.run([args.inventory, f"--source-root={source}", f"--definition-domain={domain}",
                        f"--output={catalog}", f"-p={work}", *shlex.split(selected)], check=True)
        plan = work / "plan.json"
        subprocess.run([sys.executable, tools / "generate_extension_state_plan.py",
                        "--catalog", catalog, "--policy", policy, "--source-root", source,
                        "--selection", selection, "--backend-state-policy", args.backend_policy,
                        "--backend-state-runtime", args.runtime, "--guc-manifest", args.gucs,
                        "--output", plan, "--report", work / "alignment.json"], check=True)
        subprocess.run([sys.executable, tools / "apply_replacements.py", "--tree", source,
                        "--plan", plan], check=True)
        if args.module != "pg_hint_plan":
            from timescaledb import named_locks
            flags = ["-iquote", named_locks(args.generated, work), *flags]
        objects = []
        for unit in units:
            obj = work / (unit + ".o")
            subprocess.run([args.cc, *flags, *shlex.split(args.cflags), "-fno-strict-aliasing", "-fwrapv",
                            f"-ffile-prefix-map={work}={args.module}-build", f"-ffile-prefix-map={source}={args.module}",
                            "-DPOSTGAMMA_BACKEND", "-I", root / "runtime/include",
                            "-I", args.generated / "src/include", "-I", args.generated / "src/pl/plpgsql/src",
                            "-include", root / "extensions/wasm-contrib/state.h",
                            "-c", unit, "-o", obj], cwd=source, check=True)
            objects.append(obj)
        subprocess.run([args.cc, "-r", "-nostdlib", *objects, "-o", work / output.name], check=True)
        (work / output.name).replace(output)
    print(output)


if __name__ == "__main__":
    main()
