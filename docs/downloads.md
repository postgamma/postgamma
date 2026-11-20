# Download PostGamma

Official binaries are published only after the complete release matrix passes.
GitHub Releases is the canonical home for static SDK archives, checksums, and
wheel mirrors. PyPI receives the exact same tested wheel bytes.

<div class="pg-download-status" id="release-status" markdown>

<span class="pg-card-label">CURRENT RELEASE</span>

## {{ POSTGAMMA_VERSION }} · {{ POSTGAMMA_RELEASE_STATE }}

The published PostGamma 0.1.0a1 wheels and static C SDK for Linux x86-64
embed PostgreSQL 19beta3. Install that alpha from PyPI or GitHub Releases.
For PostgreSQL 19.0, use a [source build](#source-builds).

[Open GitHub Releases]({{ POSTGAMMA_RELEASES_URL }}){ .md-button .md-button--primary }
[Read the release notes](releases/{{ POSTGAMMA_VERSION }}.md){ .md-button }

</div>

## Python

Select this alpha explicitly and let `pip` choose the wheel for the active
CPython interpreter:

```bash
python -m pip install "postgamma=={{ POSTGAMMA_VERSION }}"
```

The initial matrix contains one `manylinux_2_17_x86_64` wheel for each of
CPython 3.10, 3.11, 3.12, 3.13, and 3.14. No source distribution is published
in this release, so installation fails instead of compiling an unverified local
kernel when no compatible wheel exists.

To install a wheel downloaded from GitHub Releases:

```bash
python -m pip install ./postgamma-{{ POSTGAMMA_VERSION }}-*.whl
```

[Installation details](getting-started/installation.md) ·
[Python quickstart](getting-started/index.md)

## Static C SDK

The native release asset is:

```text
postgamma-sdk-{{ POSTGAMMA_VERSION }}-linux-x86_64.tar.gz
```

It contains `libpostgamma.a`, public headers, `postgamma.pc`, a complete
resource pack, a compiled example, and all required license notices. Download
the archive and its adjacent checksum from the same release:

```bash
sha256sum --check \
  postgamma-sdk-{{ POSTGAMMA_VERSION }}-linux-x86_64.tar.gz.sha256
tar -xzf postgamma-sdk-{{ POSTGAMMA_VERSION }}-linux-x86_64.tar.gz
```

[Static C quickstart](getting-started/c-static.md) ·
[Build and link](c/build-and-link.md)

## Threaded server

**Source build.** Build the standalone threaded PostgreSQL server with
`make threaded-postgresql-build JOBS=4`. Follow the
[server quickstart](server/quickstart.md) to install the tools, initialize a
cluster, and connect with psql.

A separate server binary archive is not yet available. The Python wheel and
static C SDK do not install a PostgreSQL server. Server packaging and platform
qualification have their own [acceptance requirements](server/compatibility.md).

## Browser preview

The WebAssembly package is currently built from source. Follow the
[browser guide](getting-started/browser.md) for build instructions, hosting
requirements, and persistence options, or try the [live psql demo](index.md#live-demo).

## Verify an embedded release

The Python and static C release includes:

| Asset | Purpose |
| --- | --- |
| `postgamma-*.whl` | Platform-specific CPython distributions |
| `postgamma-sdk-*.tar.gz` | Static C SDK and matching resource pack |
| `SHA256SUMS` | Digests for every published payload and the manifest |
| `release-manifest.json` | Version, PostgreSQL major, platform contract, roles, sizes, and tested digests |
| `LICENSE`, `NOTICE`, and third-party notices | Redistribution terms and attribution |

Verify the complete downloaded set before redistribution:

```bash
sha256sum --check SHA256SUMS
```

Release assembly uses the hashes produced by the wheel and static-SDK test
gates. A release is rejected if an asset was rebuilt or changed after those
tests.

## Native SDK binary target

| Component | Initial target |
| --- | --- |
| Operating system | Linux |
| Architecture | x86-64 |
| CPU baseline | x86-64-v1; no AVX requirement |
| libc | glibc 2.17 or newer |
| Python | CPython 3.10–3.14 |
| PostgreSQL cluster major | 19 |
| C delivery | Static SDK; versioned ABI 1.4 |

Developer builds made on newer Linux systems may require a newer glibc. Only
the official release matrix carries the `manylinux_2_17` compatibility claim.

## Source builds

The PostgreSQL 19 maintenance branch, `PGM_19_STABLE`, pins the official
`REL_19_0` release in `manifests/upstream.json`. From a checkout of that
branch, build the native packages with the pinned submodules:

```bash
git submodule update --init --recursive
make release-candidate JOBS=8
```

This produces a tested local wheel, static SDK, documentation site, and release
receipt. It does not upload or publish anything.

Run `SHOW server_version;` in a session to confirm the kernel reports
`19.0`. When moving data from the published alpha, follow the
[cluster upgrade instructions](compatibility/postgresql.md#major-upgrades).
