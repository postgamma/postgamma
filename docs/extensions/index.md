# Bundled extension SDK

PostGamma supports reviewed native extensions compiled into the private kernel.
It does not load arbitrary PostgreSQL `.so` files at runtime.

Application developers using the bundled pgvector extension should start with
[Vector search with pgvector](pgvector.md). The rest of this page describes the
C contract for authors who adapt another native extension.

## PG19 extension profile

Select `EMBEDDED_EXTENSIONS=pg19` when building a C SDK, Python wheel or Wasm
package with the following extensions alongside pgvector.

| Extension | SQL use |
| --- | --- |
| `pg_trgm` | Trigram similarity and GIN or GiST text indexes |
| `hstore` | Key-value columns with indexed containment |
| `btree_gist` | GiST equality and ordering for scalar types, including exclusion constraints that combine a key and a range |
| `citext` | Case-insensitive equality and unique constraints |
| `unaccent` | Accent removal with the bundled PostgreSQL dictionary |
| `pgmq` | Transactional queues with visibility timeouts and competing readers |
| `pg_stat_statements` | Per-instance statement execution counts and timings |
| `pg_hint_plan` | Planner hints for selected connections |
| `timescaledb` | Apache hypertables, chunk routing, time buckets and manual retention |

```sh
make EMBEDDED_EXTENSIONS=pg19 static-sdk-package python-check
make EMBEDDED_EXTENSIONS=pg19 WASM_MODE=release wasm-contrib-check wasm-package-check
```

Use `CREATE EXTENSION` with the extension's SQL name to install its SQL
objects once in each database. The sections below describe how applications
activate statement statistics, planner hints and TimescaleDB.
For example, the following constraint rejects overlapping reservations for
the same room while allowing different rooms to use the same time slot.

```sql
CREATE EXTENSION btree_gist;
CREATE TABLE reservations (
    room text,
    slot tstzrange,
    EXCLUDE USING gist (room WITH =, slot WITH &&)
);
```

### Statement statistics

Enable collection when the application opens an instance. In C, pass
`{"shared_preload_libraries", "pg_stat_statements"}` in the instance settings.
In Python, pass `settings={"shared_preload_libraries": "pg_stat_statements"}` to
`postgamma.Database(...)`. In the browser, pass `statementStatistics: true` to
`Database.open(...)`. Set the option on each open that should collect statistics.
The default leaves collection off.

Run `CREATE EXTENSION pg_stat_statements` once in each database where the
application needs the SQL views. For example, this query finds the normalized
statements with the most total execution time.

```sql
SELECT calls, total_exec_time, query
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 10;
```

### Planner hints

Run `LOAD 'pg_hint_plan'` on each connection that should recognize hint
comments. An application using a connection pool can do this during connection
initialization. For example, after creating a table named `orders`, inspect
the chosen scan with this query.

```sql
LOAD 'pg_hint_plan';
EXPLAIN SELECT /*+ SeqScan(orders) */ * FROM orders WHERE id = 42;
```

Comment hints work with `LOAD` alone. For stored hints, also run
`CREATE EXTENSION pg_hint_plan` once in the database and enable
`pg_hint_plan.enable_hint_table` on the connections that should use the table.

### Standalone PGMQ kit

For an existing PG19 native installation, `make pgmq-package` also produces a
standalone SQL kit at `build/packages/pgmq.tar.gz`. Extract it and point
`extension_control_path` at the absolute path to the extracted
`pgmq-1.13.2` directory. PostgreSQL looks for its `extension/` subdirectory.

```sql
BEGIN;
SET LOCAL extension_control_path = '$system:/opt/extensions/pgmq-1.13.2';
CREATE EXTENSION pgmq;
COMMIT;
```

### TimescaleDB Apache edition

The PG19 profile builds TimescaleDB 2.32.2 with the upstream `APACHE_ONLY`
configuration. To use it, open the native instance with
`shared_preload_libraries=timescaledb`, or use
`Database.open({timescaleDB: true})` in the browser. Supply the option again
when reopening or cloning a database that uses hypertables. To also collect statistics
on native builds, use `shared_preload_libraries=pg_stat_statements,timescaledb`.

```sql
CREATE EXTENSION timescaledb;
CREATE TABLE readings (observed_at timestamptz NOT NULL, value integer);
SELECT create_hypertable('readings', by_range('observed_at', interval '1 day'));
SELECT time_bucket('1 hour', observed_at), avg(value) FROM readings GROUP BY 1;
```

When restoring a logical backup that contains hypertables, preload TimescaleDB
on the target instance and create the extension in the target database.
Run `SELECT timescaledb_pre_restore()` there, close the connection, then
restore the dump with `pg_restore` or `db.restoreLogical(...)`. After a
successful restore, reconnect and run `SELECT timescaledb_post_restore()`.
Use this sequence when restoring over an existing database with `--clean` too.

The embedded loader defaults to zero TimescaleDB background workers. To run the
launcher and scheduler on a native instance, also supply
`timescaledb.max_background_workers=4` at startup.
An application can call `drop_chunks` to perform retention itself.
The upstream Apache build reserves `run_job`, continuous aggregation and
columnstore policies for other TimescaleDB editions.

## Why extensions are bundled

An ordinary PostgreSQL extension may assume one backend process, process-global
mutable state, `dlopen` symbol visibility, server-owned signals, unrestricted
filesystem access, or background-worker process semantics. Those assumptions
are unsafe in an embedded multi-instance host.

Bundling makes every native module part of the link closure and requires an
explicit safety declaration before it can start.

## Descriptor contract

An extension provides one immutable `pgmex_descriptor` and registers it from
`_PG_init()`:

```c
#include <postgamma/postgamma_extension.h>

static const pgmex_descriptor descriptor = {
    .struct_size = sizeof(pgmex_descriptor),
    .abi_version = PGMEX_ABI_VERSION,
    .postgresql_major = 19,
    .capabilities =
        PGMEX_CAP_THREAD_SAFE |
        PGMEX_CAP_MULTI_INSTANCE_SAFE |
        PGMEX_CAP_SESSION_MOBILITY_SAFE |
        PGMEX_CAP_PARALLEL_WORKER_SAFE,
    .id = "example",
    .sql_name = "example",
    .version = "1.0",
};

void
_PG_init(void)
{
    if (pgmex_register(&descriptor) != 0)
        elog(ERROR, "could not register example extension");
}
```

The first four safety capabilities are reviewed claims:

- no unsynchronized process-global mutable state;
- complete instance isolation;
- logical-session state survives carrier changes;
- parallel-worker entry points do not require connection or session state.

## Lifecycle

The SDK distinguishes library initialization, instance shared-memory request,
instance startup, instance shutdown, session initialization, explicit session
reset, and session destruction. Extension state must live in the corresponding
instance or session storage rather than a hidden C global.

Parallel workers have instance identity but connection id zero and no logical
session state. An SQL function using session state must be declared
`PARALLEL RESTRICTED` or `PARALLEL UNSAFE`.

## Resources

Read-only resources must be declared in the extension build manifest and are
resolved relative to the installed resource pack. `pgmex_resource_read()`
rejects undeclared paths, dot components, and host-working-directory fallback.

Instance shared memory and filesystem reads require their matching capability
bits. Background workers, filesystem writes, host-library dependencies, and
process-global state are rejected by SDK ABI v1.

## Packaging

The extension object, control file, SQL files, and declared resources are
selected by a versioned build manifest. The build generates the static module
registry and validates symbols, state ownership, permissions, lifecycle hooks,
and package hashes before linking the kernel.
