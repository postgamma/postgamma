"""Package the pinned, SQL-only PGMQ extension with the upstream install layout."""

import argparse
import json
import re
import shutil
from pathlib import Path, PurePosixPath

from artifact_io import sha256
from package_static_sdk import PayloadFile, archive_bytes, atomic_write, tree_sha256


def resources(root: Path):
    upstream = root / "third_party/pgmq"
    extension = upstream / "pgmq-extension"
    control = extension / "pgmq.control"
    version = re.search(r"^default_version\s*=\s*'([\d.]+)'$", control.read_text(), re.M)[1]
    sql = extension / "sql"
    resources = {path.name: path for path in sorted(sql.glob("pgmq--*--*.sql"))}
    resources[control.name] = control
    resources[f"pgmq--{version}.sql"] = sql / "pgmq.sql"
    return version, resources


def install(root: Path, share: Path) -> None:
    _, entries = resources(root)
    directory = share / "extension"
    directory.mkdir(parents=True, exist_ok=True)
    for name, source in entries.items():
        shutil.copyfile(source, directory / name)
    licenses = share / "licenses"
    licenses.mkdir(exist_ok=True)
    shutil.copyfile(root / "third_party/pgmq/LICENSE", licenses / "pgmq-LICENSE")


def package(root: Path, output: Path) -> None:
    version, entries = resources(root)
    sources = {PurePosixPath("extension", name): source for name, source in entries.items()}
    sources[PurePosixPath("LICENSE.pgmq")] = root / "third_party/pgmq/LICENSE"
    files = [PayloadFile(path, source, 0o644, source.stat().st_size, sha256(source))
             for path, source in sorted(sources.items())]
    manifest = {
        "name": "pgmq", "version": version, "payload_tree_sha256": tree_sha256(files),
        "sha256": {str(entry.logical_path): entry.sha256 for entry in files},
    }
    atomic_write(output, archive_bytes(
        archive_root=f"pgmq-{version}", directories=(), files=files, epoch=0,
        manifest=(json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(),
    ))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--output", type=Path)
    output.add_argument("--install-root", type=Path)
    args = parser.parse_args()
    if args.install_root:
        from build_resource_pack import find_installed_prefix
        install(args.root, find_installed_prefix(args.install_root) / "share")
    else:
        package(args.root, args.output)
