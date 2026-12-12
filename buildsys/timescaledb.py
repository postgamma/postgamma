"""Build configuration, SQL resources and static interfaces of TimescaleDB Apache."""

import os
import platform
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from wasm_toolchain import read_json


MODULES = ("timescaledb", "timescaledb_versioned")


def configure(root, source, output, *, wasm=False, sql=False):
    pin = read_json(root / "manifests/ownership/extensions/timescaledb.json")["upstream"]
    version = re.search(r"^version = ([\d.]+)$", (source / "version.config").read_text(), re.M)[1]
    if version != pin["version"]:
        raise ValueError("TimescaleDB release does not match the reviewed pin")
    cmake = os.environ.get("CMAKE")
    if not cmake:
        cmake = shutil.which("cmake")
        if cmake:
            version_text = subprocess.check_output([cmake, "--version"], text=True)
            installed = re.match(r"cmake version (\d+)\.(\d+)", version_text)
            if not installed or tuple(map(int, installed.groups())) < (3, 15):
                cmake = None
    if not cmake:
        if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
            raise ValueError("The TimescaleDB build requires CMake 3.15 or newer")
        # The four Linux targets already use this checksum-pinned host tool.
        from types import SimpleNamespace
        from wasm_host_tools import cmake_tool
        profile = read_json(root / "manifests/profiles/wasm-emscripten.json")
        deps = Path(os.environ.get("WASM_DEPS_DIR", root / ".deps/wasm")).resolve()
        cmake = cmake_tool(SimpleNamespace(profile=profile, deps=deps))
    subprocess.run([cmake, "-S", root / "extensions/timescaledb", "-B", output,
                    f"-DTS_SOURCE={source}", f"-DTS_VERSION={version}",
                    f"-DEXT_GIT_COMMIT_HASH={pin['commit']}",
                    "-DTS_TARGET_SYSTEM=" + ("Emscripten" if wasm else platform.system()),
                    "-DTS_TARGET_PROCESSOR=" + ("wasm32" if wasm else platform.machine()),
                    "-DTS_POINTER_BYTES=" + str(4 if wasm else struct.calcsize("P")),
                    "-DTS_SQL=" + ("ON" if sql else "OFF")], check=True)
    return cmake


def named_locks(postgres, work):
    # Stock lwlocknames.h indexes MainLWLockArray directly. Use the kernel's
    # adapted generator so each extension resolves locks inside its instance.
    include = work / "include"
    (include / "storage").mkdir(exist_ok=True, parents=True)
    pg = postgres / "src"
    subprocess.run(["perl", pg / "backend/storage/lmgr/generate-lwlocknames.pl",
                    "--outdir", include / "storage", pg / "include/storage/lwlocklist.h",
                    pg / "backend/utils/activity/wait_event_names.txt"], check=True)
    return include


def modules(root, major, capabilities):
    upstream = "third_party/timescaledb/"
    version = read_json(root / "manifests/ownership/extensions/timescaledb.json")["upstream"]["version"]
    exports = read_json(root / "extensions/timescaledb/fmgr.json")
    for name in MODULES:
        loader = name == "timescaledb"
        entries = exports[name]
        symbols = sorted(["Pg_magic_func", "_PG_init", *entries, *("pg_finfo_" + s for s in entries)])
        yield {
            "id": name, "logical_name": "timescaledb" if loader else "timescaledb-" + version,
            "version": version, "postgresql_major": major,
            "sdk_contract": False, "sdk_abi_version": 0, "state_policy": None,
            "lifecycle": [], "dependencies": [] if loader else ["timescaledb"],
            "capabilities": {**capabilities, "instance-shmem": True, "background-worker": True,
                             "filesystem-write": True},
            "build": {"kind": "project-source", "source": upstream + ("src/loader/loader.c" if loader else "src/init.c")},
            "symbols": [{"logical_name": sym, "linker_name": f"postgamma_module_{name}_{sym}"} for sym in symbols],
            "resources": [{"kind": "data", "source": upstream + file,
                           "logical_path": "share/licenses/timescaledb-" + file, "required": True}
                          for file in ("LICENSE", "LICENSE-APACHE", "NOTICE")] if loader else [],
        }


def install(root, share):
    source = root / "third_party/timescaledb"
    directory = share / "extension"
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        build = Path(temporary)
        cmake = configure(root, source, build, sql=True)
        subprocess.run([cmake, "--build", build, "--target", "sqlfile", "sqlupdatescripts"], check=True)
        entries = sorted((build / "sql").glob("timescaledb--*.sql"))
        control = build / "timescaledb.control"
        version = re.search(r"^default_version = '([^']+)'$", control.read_text(), re.M)[1]
        script = build / "sql" / f"timescaledb--{version}.sql"
        if script not in entries or len(entries) < 2:
            raise ValueError("Incomplete TimescaleDB install and update scripts")
        exports = read_json(root / "extensions/timescaledb/fmgr.json")
        for library, symbol in re.findall(r"'\$libdir/(timescaledb[^']*)'\s*,\s*'(\w+)'", script.read_text()):
            name = {"timescaledb": "timescaledb", "timescaledb-" + version: "timescaledb_versioned"}[library]
            if symbol not in exports[name]:
                raise ValueError(f"Unregistered TimescaleDB SQL function {library}/{symbol}")
        for path in [control, *entries]:
            shutil.copyfile(path, directory / path.name)


if __name__ == "__main__":
    import argparse
    from build_resource_pack import find_installed_prefix
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--install-root", type=Path, required=True)
    args = parser.parse_args()
    install(args.root.resolve(), find_installed_prefix(args.install_root) / "share")
