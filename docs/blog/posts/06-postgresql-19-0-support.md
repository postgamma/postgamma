---
title: PostGamma supports PostgreSQL 19.0
description: Native and browser builds now use the official PostgreSQL 19.0 release. The published 0.1.0a1 packages still embed 19beta3.
author: Shujie Zhang
categories:
  - Announcements
draft: false
date: 2026-11-29
slug: postgresql-19-0-support
cover: assets/images/blog/postgresql-19-0-support.webp
cover_alt: A blue elephant crosses a stone viaduct above a mountain river at sunrise.
---

# PostGamma supports PostgreSQL 19.0

PostGamma source builds now use the official PostgreSQL 19.0 release. The
embedded Python and C libraries, threaded server, and WebAssembly browser
preview all build from the same upstream tag, `REL_19_0`.

We verified PostGamma commit `319e0c788d` on CentOS 7.2, Ubuntu 16.04,
Rocky Linux 9.8, and Ubuntu 24.04. Each system passed its native tests and
all 24 stages of the weekly WebAssembly release suite. On all four systems,
Chromium, Firefox, and Linux WebKit ran the packaged database both in memory
and with persistent browser storage (OPFS).

We also took the static C SDK and CPython 3.11 wheel built on CentOS and ran
them on the other three systems. Their checksums and the wheel's build
receipt matched the CentOS originals.

## Which build should I use?

For PostgreSQL 19.0, [build PostGamma from source](../../downloads.md#source-builds).
The published PostGamma 0.1.0a1 wheel and static SDK still embed PostgreSQL
19beta3. To check the kernel in an open session, run

```sql
SHOW server_version;
```

A build from the new pin returns `19.0`. If you have data in a 19beta3
cluster, take a logical dump with the old build and restore it into a fresh
19.0 cluster. See the [cluster upgrade guide](../../compatibility/postgresql.md#major-upgrades).
