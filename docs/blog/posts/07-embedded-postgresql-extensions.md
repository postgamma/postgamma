---
title: PostgreSQL Extensions in Embedded PostGamma
description: Roll back a queued job, search embeddings, and aggregate readings with PostgreSQL 19 extensions in a native application or a browser.
author: Shujie Zhang
categories:
  - Engineering
draft: false
date: 2026-12-12
slug: embedded-postgresql-extensions
cover: assets/images/blog/embedded-postgresql-extensions.webp
cover_alt: Colorful wooden blocks fit into slots in the side of a blue wooden elephant.
---

# PostgreSQL Extensions in Embedded PostGamma

Suppose a notes app saves a document and queues a job to compute its
embedding. What happens if the save fails after the app has already sent
the message?

With PGMQ, the queue lives in PostgreSQL. The app can put the document and
the message in the same transaction. Try this in a fresh database with
PostGamma's `pg19` extension profile, using autocommit for the setup.

```sql
CREATE EXTENSION pgmq;
SELECT pgmq.create('embed_notes');
CREATE TABLE notes (id integer PRIMARY KEY, body text);

BEGIN;
INSERT INTO notes VALUES (1, 'The morning train');
SELECT pgmq.send('embed_notes', '{"note_id": 1}'::jsonb);
ROLLBACK;

SELECT count(*) FROM notes;
SELECT count(*) FROM pgmq.read('embed_notes', 30, 1);
```

Both counts are zero. Even though `pgmq.send` returned a message ID,
the rollback removed the message along with the note. Run just the
`BEGIN` through `ROLLBACK` block again, replacing `ROLLBACK` with
`COMMIT`. Now a reader can claim the job. The 30-second visibility
timeout gives it time to work before another reader can see the message
again. A worker that retries a job can use the note ID to update the same
row.

## From a queue message to a vector search

The application computes the embedding. PostgreSQL stores it and finds
nearby notes. For a small example, use three-dimensional vectors and
run the following after committing the note above. The SQL name of
pgvector is `vector`.

```sql
CREATE EXTENSION vector;
ALTER TABLE notes ADD COLUMN embedding vector(3);
UPDATE notes SET embedding = '[1,0,0]' WHERE id = 1;
INSERT INTO notes VALUES (2, 'A walk home', '[0,1,0]');

SELECT body
FROM notes
ORDER BY embedding <-> '[0.9,0.1,0]'
LIMIT 1;
```

The result is `The morning train`. The `<->` operator orders these vectors
by Euclidean distance. The same SQL works through the C SDK, the Python
wheel and the WebAssembly package.

## What the application chooses

PostGamma bundles extension code and SQL files at build time. This lets a
browser resolve a native extension's functions inside the Wasm module.
The database still needs its own catalog entries for types, operators and
functions. That is what `CREATE EXTENSION` installs in each database.

To build the packages from the PostgreSQL 19 source tree, run

```sh
make EMBEDDED_EXTENSIONS=pg19 static-sdk-package python-check
make EMBEDDED_EXTENSIONS=pg19 WASM_MODE=release wasm-contrib-check wasm-package-check
```

The profile includes ten extensions. Alongside PGMQ and pgvector,
`pg_trgm` supports fuzzy text search, `unaccent` removes accents and
`citext` provides case-insensitive comparisons. Use `hstore` for key-value
data and `btree_gist` for constraints such as preventing overlapping
bookings for the same room.

The remaining three extensions also involve a choice about when to run
code. These choices matter when an application opens several databases
or connections in one process.

- **Statement statistics.** To collect statistics, preload
  `pg_stat_statements` each time you open the instance. In the browser,
  pass `statementStatistics: true` to `Database.open`. Run
  `CREATE EXTENSION pg_stat_statements` in the database where you want
  to query the views.
- **Planner hints.** Run `LOAD 'pg_hint_plan'` on the connection that
  should interpret hints. Another connection can run the same SQL
  without interpreting the hint comments.
- **Time series.** Preload `timescaledb` on native builds or pass
  `timescaleDB: true` to `Database.open` in the browser. Supply that
  option again when reopening a database with hypertables.

## Counting work by the hour

With TimescaleDB enabled, the app can track how long its embedding jobs
take. Here two jobs fall in the same UTC hour and one in the next.

```sql
CREATE EXTENSION timescaledb;
CREATE TABLE jobs (finished_at timestamptz NOT NULL, elapsed_ms integer);
SELECT create_hypertable('jobs', by_range('finished_at', interval '1 day'));
INSERT INTO jobs VALUES
    ('2026-12-01 09:10+00', 40),
    ('2026-12-01 09:55+00', 60),
    ('2026-12-01 10:05+00', 90);

SELECT time_bucket('1 hour', finished_at) AS hour, avg(elapsed_ms) AS mean_ms
FROM jobs GROUP BY 1 ORDER BY 1;
```

The hourly averages are 50 and 90 milliseconds. These are example inputs.
The application can call `drop_chunks` itself to retire old measurements.

We build TimescaleDB 2.32.2 with `APACHE_ONLY`. In a separate native test
we set `timescaledb.max_background_workers=4` and observed both the
launcher and scheduler in `pg_stat_activity`. Calling `run_job` still
returned SQLSTATE `0A000` because the Apache edition excludes that
function. The browser runs with zero TimescaleDB background workers.

## What the browser pays

Bundling code has a cost even if the application leaves the optional
features off. On Rocky Linux 9.8 we built two release packages from the
same commit. The `standard` package included pgvector, `pg_trgm` and
`hstore`. Its npm archive was **4,046,779 bytes**. The ten-extension
`pg19` archive was **8,187,871 bytes**, an increase of 102.3%.

We served both builds over local HTTP with caching disabled. Each sample
used a fresh browser process and an in-memory database. We timed the
interval from importing the JavaScript module through the first successful
`SELECT 1`, excluding browser launch and page navigation. These are
medians of three runs per configuration with statistics, hints and
TimescaleDB left off.

| Browser | Standard | PG19 | Increase |
| --- | ---: | ---: | ---: |
| Chromium | 3.297 s | 3.449 s | 4.6% |
| Firefox | 2.957 s | 3.229 s | 9.2% |
| WebKit | 3.341 s | 3.599 s | 7.7% |

For an app that only needs vector search, the smaller package already
has the distance operator used above. The transactional queue in the
first example is a reason to choose the larger package.

We tested commit `12b51a1da3` on CentOS 7.2, Ubuntu 24.04, Ubuntu 16.04
and Rocky Linux 9.8. All four passed the native tests and all 24 stages
of the weekly Wasm release suite. Chromium, Firefox and Linux WebKit
each ran the packaged database in memory and with persistent storage
in the origin private file system (OPFS). The other three systems also
ran the original CentOS C SDK and CPython 3.11 wheel.

See the [PG19 extension guide](../../extensions/index.md#pg19-extension-profile)
for native startup settings and the restore sequence for hypertables.
