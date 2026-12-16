# SkillLedger

[![CI](https://github.com/mrudulaeluri29/skillledger/actions/workflows/ci.yml/badge.svg)](https://github.com/mrudulaeluri29/skillledger/actions/workflows/ci.yml)

SkillLedger is a career verification platform for universities. Students log internships, assigned
mentors approve or reject them, companies post openings and review applications, and verified
experiences can be shared on a campus feed. Every approval and rejection is written to a
tamper-evident ledger: a SHA-256 hash chain kept by PostgreSQL itself.

**Demo video:** https://youtu.be/unPxHn7n2Qs

## Why

Internship claims on resumes are self-reported and hard to check. SkillLedger makes a mentor's
decision the source of truth and makes that decision hard to rewrite quietly:

- A decision can only be made once. The database rejects any later change or deletion.
- Each decision is appended to a global hash chain, so editing any past entry breaks every link
  after it, and a verifier reports the exact row.
- Business rules (only verified internships can be posted, only verified companies can have active
  postings) are enforced by database triggers, so they hold for every client, not just this app.

## Run it in one command

```bash
docker compose up
```

Then open http://127.0.0.1:5000. On first start, Compose builds the app image, starts PostgreSQL 16,
applies `db/schema.sql`, `db/indexes.sql` and `db/seed.sql`, and creates a least-privilege database
role for the app. Ports are bound to 127.0.0.1 only. To start from scratch, run `docker compose down --volumes`.

### Local demo credentials

> These accounts exist only in `db/seed.sql`, for local use. They are not for any shared or public
> deployment. Every account uses the password **`demo-password`**.

| Role | Email |
|---|---|
| Admin | `admin@demo.skillledger.local` |
| Mentor | `mentor@demo.skillledger.local`, `mentor2@demo.skillledger.local` |
| Student | `student@demo.skillledger.local`, `student2@demo.skillledger.local`, `student3@demo.skillledger.local` (no mentor yet) |
| Company | `company@demo.skillledger.local` (verified), `pending@demo.skillledger.local` (awaiting verification) |

### Running without Docker

```bash
createdb skillledger
```

```bash
psql -d skillledger -v ON_ERROR_STOP=1 -f db/schema.sql -f db/indexes.sql -f db/seed.sql
```

```bash
cp .env.example .env    # then set SECRET_KEY and DATABASE_URL
```

```bash
pip install -r requirements.txt && python app.py
```

`SECRET_KEY` and `DATABASE_URL` are read only from the environment (or `.env`), and the app refuses
to start if either is missing. Debug mode is off unless `FLASK_DEBUG=1`. The development server
binds to `127.0.0.1` unless `HOST` is set.

## Architecture

```mermaid
flowchart LR
    Browser["Browser<br/>Jinja + Bootstrap 5"] -->|HTTP, CSRF-protected forms| App

    subgraph App["Flask app (gunicorn)"]
        direction TB
        BP["Blueprints<br/>auth, student, mentor,<br/>company, admin, feed"]
        RBAC["role_required()<br/>Flask-Login sessions"]
        Q["queries.py<br/>every page's SELECTs"]
        M["models.py<br/>SQLAlchemy ORM"]
        BP --> RBAC
        BP --> Q --> M
    end

    App -->|least-privilege role| DB

    subgraph DB["PostgreSQL 16, schema skillledger"]
        direction TB
        T["Tables + constraints"]
        TR["Triggers<br/>status sync, decision guard,<br/>post guard, company gate"]
        L["verification_ledger<br/>append-only hash chain"]
        V["verify_ledger_chain()"]
        TR -->|appends on decision| L
        V -->|recomputes| L
    end

    CLI["scripts/verify_chain.py<br/>independent Python verifier"] --> DB
    Admin["/admin/ledger page"] --> V
    Tools["generate_data.py, benchmark.py,<br/>loadtest/k6.js"] --> App
    Tools --> DB
```

## Schema

```mermaid
erDiagram
    MENTOR ||--o{ STUDENT : mentors
    STUDENT ||--o{ INTERNSHIP : logs
    INTERNSHIP ||--o| VERIFICATION : "reviewed by (1:1)"
    MENTOR ||--o{ VERIFICATION : decides
    INTERNSHIP ||--o{ CERTIFICATE : has
    INTERNSHIP ||--o{ VERIFICATION_LEDGER : "history (RESTRICT)"
    MENTOR ||--o{ VERIFICATION_LEDGER : "recorded (RESTRICT)"
    STUDENT ||--o{ STUDENT_SKILL : has
    SKILL ||--o{ STUDENT_SKILL : "used in"
    COMPANY ||--o{ INTERNSHIP_POSTING : publishes
    INTERNSHIP_POSTING ||--o{ APPLICATION : receives
    STUDENT ||--o{ APPLICATION : submits
    INTERNSHIP ||--o{ POST : "shared as (verified only)"
    STUDENT ||--o{ POST : writes
    POST ||--o{ COMMENT : has
    POST ||--o{ LIKE : has
    STUDENT ||--o{ COMMENT : writes
    STUDENT ||--o{ LIKE : gives

    VERIFICATION_LEDGER {
        int ledger_id PK
        bigint chain_seq UK "position in the global chain"
        int internship_id FK
        int mentor_id FK
        varchar action "APPROVE, REJECT, CERT_ATTACH"
        char64 previous_hash UK "hash of entry chain_seq - 1"
        char64 hash_value
        timestamp timestamp "set by the trigger, UTC"
    }
```

15 tables: `administrator`, `mentor`, `student`, `skill`, `student_skill`, `internship`,
`verification`, `certificate`, `verification_ledger`, `company`, `internship_posting`,
`application`, `post`, `comment`, `like`. The full definitions are in [`db/schema.sql`](db/schema.sql).

Rules enforced by triggers:

| Trigger | Table | Rule |
|---|---|---|
| `t_verification_guard_biud` | verification | A decided (Approved/Rejected) verification cannot be changed or deleted. Sets `verified_on`. |
| `t_sync_verification_aiud` | verification | Mirrors the decision onto `internship.status`/`verified`. On a new decision it appends a ledger entry. Deleting a Pending verification returns the internship to Draft. |
| `t_post_verified_biu` | post | Posts are allowed only on the author's own verified internship. |
| `t_posting_company_chk_biu` | internship_posting | Only verified companies may have active postings. |
| `t_vl_append_bi` | verification_ledger | Serializes appends, then sets `chain_seq`, `previous_hash`, `timestamp` and `hash_value`. |
| `t_vl_block_ud`, `t_vl_block_truncate` | verification_ledger | UPDATE, DELETE and TRUNCATE raise an error. |

## How the ledger works, and why

**One hash, computed in one place.** The canonical entry hash is defined once, in the SQL function
`ledger_entry_hash()`:

```
hash_value = sha256( previous_hash | internship_id | mentor_id | action | timestamp )
```

`previous_hash` is the empty string for the first entry, and the timestamp is formatted as
`YYYY-MM-DDTHH24:MI:SS.US` (UTC). The `BEFORE INSERT` trigger computes the hash. Clients insert only
`(internship_id, mentor_id, action)`, and any value they send for the chain columns is overwritten.
The app never writes to the ledger directly: the `verification` trigger appends the entry in the
same transaction as the decision. That way no code path can approve without a ledger entry.

**One global chain.** Every entry links to the previous entry of the whole ledger, not to the
previous entry for the same internship. Altering any row therefore breaks verification at that row,
and rewriting a row's hash too breaks the link from the next row.

**No forks under concurrency.** Two concurrent approvals would otherwise both read the same head and
chain off it. The insert trigger takes `pg_advisory_xact_lock` before reading the head, so appends
happen one at a time. The lock is held until commit, and under READ COMMITTED each statement in the
trigger takes a fresh snapshot, so the next writer sees the entry just committed. The schema
backs this up: `UNIQUE (chain_seq)` and `UNIQUE (previous_hash)` make a fork impossible to store
even if the lock were bypassed. The trigger also refuses to run under REPEATABLE READ or
SERIALIZABLE, where a stale snapshot could read an old head. `tests/test_concurrency.py` fires 64
approvals at once and checks that the result is one linear chain. With the lock removed, the same
test fails on `uq_vl_chain_seq`.

**Tampering fails loudly.** UPDATE, DELETE and TRUNCATE on the ledger raise an exception. (They used
to be `DO INSTEAD NOTHING` rules, which made tampering attempts "succeed" with zero rows changed.)
In Docker, the app's database role also has no UPDATE, DELETE or TRUNCATE privilege on the ledger,
and cannot disable triggers. The ledger's foreign key to `internship` is `ON DELETE RESTRICT`, so
deleting an internship or its student cannot cascade into the history. Draft internships, which
have no ledger rows, can still be deleted.

**Verifying the chain.** There are two independent verifiers. Both walk the chain in `chain_seq`
order, recompute every hash, check every link, and report the first broken row:

- `verify_ledger_chain()` in SQL. The admin page at `/admin/ledger` uses it, and also shows the
  current head hash.
- `scripts/verify_chain.py`, a separate Python implementation of the hash, so a bug in the SQL
  definition cannot hide itself. `--engine both` runs both and fails if they disagree.

What the verifier can and cannot catch:

| Tampering | Detected at |
|---|---|
| Any field of row *k* changed | row *k* (stored hash ≠ recomputed hash) |
| Row *k* changed and its hash recomputed | row *k+1* (its `previous_hash` no longer matches) |
| Row *k* deleted | row *k+1* (sequence gap) |
| The newest row changed and rehashed | **not by the chain alone.** Compare the head hash with a copy saved earlier (see Limitations). |

## Key design decisions and tradeoffs

| Decision | Why | Cost |
|---|---|---|
| Hashing and ledger appends happen in database triggers | One implementation; every client gets it; the decision and its ledger entry commit or roll back together | Logic lives in PL/pgSQL, which is less visible to app developers; covered by 82 ledger and trigger tests |
| One global chain, serialized with an advisory lock | Any edit breaks all later links; forks are impossible | Ledger appends are serialized. The 60 s load test recorded 825 approvals alongside 24,702 page reads, with approve p95 of 150 ms. A much higher write rate would need batching or partitioned chains. |
| Decided verifications are immutable | A decision and its ledger entry cannot drift apart | A Rejected internship cannot be resubmitted. Supporting resubmission needs a new verification model with several verifications per internship. |
| `ON DELETE RESTRICT` from ledger to internship | History cannot vanish through a cascade | A student or internship with history cannot be hard-deleted. That is intended. |
| Read queries live in `queries.py` | The benchmark times exactly what the routes run | One extra module |
| Offset pagination without COUNT(*) | Fetching `page_size + 1` rows shows whether a next page exists, without a full count | Deep pages cost more (feed page 50 is about 5x page 1). Keyset pagination is a next step. |
| Indexes in a separate `db/indexes.sql` | The benchmark can drop and restore them to measure their effect | Two files to apply |
| No separate index on `application.posting_id` or `like.post_id` | The leading column of `uq_app_unique (posting_id, student_id)` and of the like primary key already serves those lookups. The plans in `results/explain/` show it being used. | None |
| Sync gunicorn workers | Simple and predictable | Throughput is bounded by worker count; see the load test |

## Measured results

Every number below comes from a file in [`results/`](results/) and can be regenerated with the
command shown. All measurements were taken on one Linux machine with 4 vCPUs and 15 GB RAM. The
app (gunicorn, 4 workers), PostgreSQL 16.15 (default settings: `shared_buffers` 128 MB) and k6
shared that machine, so they competed for CPU. Your numbers will differ, so rerun the commands.

### Dataset

```bash
python scripts/generate_data.py --database-url "$BENCH_DB" --reset --summary results/dataset.json
```

| Table | Rows | | Table | Rows |
|---|---:|---|---|---:|
| student | 20,000 | | verification_ledger | 95,065 |
| mentor | 300 | | internship_posting | 5,000 |
| company | 500 | | application | 50,000 |
| internship | 100,000 | | post | 50,000 |
| verification | 100,000 (75,893 approved, 19,172 rejected, 4,935 pending) | | like | 200,000 |
| student_skill | 67,113 | | comment | 50,000 |

Generation takes 22–24 s (`results/dataset.json`). The database is 143 MB. Every ledger entry is
hashed and chained by the real triggers: verifications are loaded as Pending and then decided with
batched UPDATEs.

### Query latency, before and after indexes

```bash
python scripts/benchmark.py --database-url "$BENCH_DB" --iterations 100
```

Each query was run 100 times after 5 warm-up runs, with ids drawn from a seeded random sequence.
The timer covers the full call through SQLAlchemy, including eager-load queries and building rows.
"Before" means every index in `db/indexes.sql` was dropped; indexes that back constraints (primary
keys and unique constraints) exist in both phases. EXPLAIN (ANALYZE, BUFFERS) output for every
statement is in `results/explain/before/` and `results/explain/after/`.

| Query | p50 before | p95 before | p50 after | p95 after | p50 speedup |
|---|---:|---:|---:|---:|---:|
| Mentor: pending verifications list | 6.65 ms | 7.39 ms | 1.44 ms | 1.71 ms | 4.6x |
| Mentor: dashboard (students + pending count) | 22.96 ms | 26.98 ms | 6.78 ms | 9.14 ms | 3.4x |
| Student: dashboard (internships + 5 postings) | 6.38 ms | 7.10 ms | 1.36 ms | 1.93 ms | 4.7x |
| Company: applications page | 5.58 ms | 6.77 ms | 6.36 ms | 8.79 ms | 0.9x |
| Feed: public feed, page 1 | 95.80 ms | 106.89 ms | 1.99 ms | 2.48 ms | 48.2x |
| Feed: public feed, page 50 | 1666.78 ms | 1776.89 ms | 9.65 ms | 11.66 ms | 172.8x |
| Admin: dashboard counters | 22.33 ms | 26.00 ms | 15.76 ms | 17.18 ms | 1.4x |
| Admin analytics: top skills | 13.59 ms | 16.09 ms | 13.28 ms | 14.95 ms | 1.0x |
| Admin analytics: internships per department | 31.02 ms | 37.29 ms | 31.63 ms | 35.80 ms | 1.0x |
| Admin analytics: verifications per mentor | 26.24 ms | 29.40 ms | 26.70 ms | 33.12 ms | 1.0x |

What the numbers show:

- **Feed.** Without `ix_comment_post_id`, each post's comment count scanned the whole comment table.
  Without `ix_post_created_at`, every page view sorted all public posts.
- **Mentor and student pages.** In the database these went from a sequential scan to an index scan:
  EXPLAIN execution time for the pending list went from 8.0 ms to 0.21 ms. What remains of the
  1.4 ms page time is mostly Python and ORM work.
- **Company applications: no measurable change.** Applications are already found through
  `uq_app_unique`, and `internship_posting` has only 5,000 rows. EXPLAIN time moved from 1.6 ms to
  1.4 ms, and about 4 ms of the roughly 6 ms page time is ORM work and the eager load of each
  applicant's skills. The 0.9x is run-to-run noise in that ORM time.
- **Admin analytics: no gain, as expected.** These queries aggregate whole tables, so an index
  cannot help. Precomputed rollups are a next step.

### Load test

```bash
DATABASE_URL="$BENCH_DB" BASE_URL=http://127.0.0.1:5000 scripts/run_loadtest.sh
```

The app ran with `gunicorn --workers 4` against the scale dataset, for 60 seconds, with 55 virtual
users (VUs):

- 40 student VUs alternate dashboard and feed requests with no think time.
- 10 mentor VUs open their pending list and approve one verification, pausing 0.5 s after each
  approval.
- 5 VUs log in repeatedly. Each login verifies a Werkzeug scrypt password hash, which is
  deliberately slow.

Every user logs in through the real CSRF-protected form.

| Endpoint | Requests | Requests/s | p50 | p95 |
|---|---:|---:|---:|---:|
| All requests (incl. 1,308 login-form GETs) | 28,147 | 464.8 | 93.17 ms | 157.46 ms |
| Student dashboard | 11,911 | 196.7 | 90.19 ms | 152.16 ms |
| Public feed (pages 1–3) | 11,911 | 196.7 | 93.50 ms | 153.03 ms |
| Mentor pending list | 880 | 14.5 | 103.22 ms | 153.90 ms |
| Mentor approve | 829 | 13.7 | 74.80 ms | 150.02 ms |
| Login (POST) | 1,308 | 21.6 | 160.89 ms | 239.66 ms |

0 failed requests, and 100% of content checks passed (`results/k6-summary.json`, `results/loadtest.json`).
Because student VUs have no think time, the latencies are mostly queueing for the 4 workers at
saturation, not query time.

**Chain after the load test.** The ledger went from 95,065 to 95,890 entries: 825 approvals were
recorded from 829 approve requests. The other 4 hit verifications that were already decided and
were refused, with no duplicate entries. Both verifiers report the chain valid
(`results/verify_after_loadtest.json`): all 95,890 entries recomputed in 0.92 s (Python) and
0.67 s (SQL). After the run, the number of decided verifications equals the number of ledger
entries, and no internship has more than one entry.

### Tests

```bash
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/skillledger_test python -m pytest --cov
```

**374 tests, 92% branch coverage**, all against a real PostgreSQL (the test database is recreated
from `db/schema.sql` on each run). Coverage counts the app, `ledger.py`, `scripts/verify_chain.py`
and `scripts/tamper_demo.py`. It excludes the benchmark and data-generation tools, which are
exercised by the runs above instead.

| File | What it covers |
|---|---|
| `test_triggers.py` | Status sync, `verified_on`, immutable decisions, the post guard (unverified internship and someone else's internship), the company gate |
| `test_ledger.py` | Chain links, hash inputs, Python and SQL hash agreement, append-only enforcement, RESTRICT, Draft deletion, the isolation guard, the fork constraint, and tamper detection for every field at every row |
| `test_concurrency.py` | 64 simultaneous approvals, mixed approvals and rejections, a rollback, and duplicate approvals through the app |
| `test_constraints.py` | Duplicate applications, likes and verifications, date order, rating, proficiency and year ranges, status enums |
| `test_rbac.py` | 5 roles × 44 protected routes, a guard that fails when a new route is missing from the matrix, and object ownership |
| `test_routes.py` | Smoke and flow tests for every blueprint |
| `test_app_config.py`, `test_verify_chain_cli.py`, `test_tamper_demo.py` | Startup config, CSRF, CLI exit codes, and the demo below |

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the full suite with coverage
against a PostgreSQL 16 service on every push. A second job runs `docker compose up --wait` and
checks `/healthz` and the ledger verifier.

## A failure, shown on purpose

```bash
python scripts/tamper_demo.py --server-url postgresql://postgres:postgres@localhost:5432/postgres
```

The demo builds a throwaway database from the schema and seed and records five decisions. It tries
to edit a ledger entry normally, then edits one as a superuser who bypasses triggers. Output, from
`results/tamper_demo.txt`:

```
$ python scripts/verify_chain.py --engine both
[python] chain VALID: 5 entries checked in 0.001s
[python] head: chain_seq=5 hash=9a605e4f57cf516b286b13f220dc5788af29ec4daa4f147abc704cc5cc814495
[sql] chain VALID: 5 entries checked in 0.002s
[sql] head: chain_seq=5 hash=9a605e4f57cf516b286b13f220dc5788af29ec4daa4f147abc704cc5cc814495

$ psql -c "UPDATE skillledger.verification_ledger SET action = 'REJECT' WHERE chain_seq = 3"
ERROR:  verification_ledger is append-only: UPDATE is not allowed

$ # as a superuser, bypassing triggers:
SET session_replication_role = replica;
UPDATE skillledger.verification_ledger SET action = 'REJECT' WHERE chain_seq = 3;
UPDATE 1

$ python scripts/verify_chain.py --engine both --all
[python] chain BROKEN: 5 entries checked in 0.001s
[python] broken links found: 1
[python]   ledger_id=3 chain_seq=3: stored hash does not match recomputed hash (entry fields altered)
[sql] chain BROKEN: 5 entries checked in 0.002s
[sql] broken links found: 1
[sql]   ledger_id=3 chain_seq=3: stored hash does not match recomputed hash (entry fields altered)
(exit status 1)
```

The head hash differs from run to run because each entry's timestamp is part of its hash.
`/admin/ledger` shows the same failure in red.

## Limitations and next steps

- **The newest entry needs an external anchor.** Someone with superuser access who rewrites the last
  entry and recomputes its hash leaves a chain that still verifies (see
  `test_rewriting_the_last_row_is_only_caught_against_a_saved_head`). The same is true for anyone
  who rewrites the whole chain. The fix is to publish the head hash periodically somewhere the
  database's administrators cannot change (signed, emailed, or written to an external append-only
  store) and compare against it.
- **Superusers can still bypass triggers.** The design makes tampering detectable, not impossible.
  The app's own database role cannot bypass the triggers.
- **Ledger appends are serialized.** That is fine at the measured approval rate. Much higher write
  rates would need batched appends or per-partition chains anchored to a global root.
- **Not measured:** browser-side page load time, behaviour on multiple hosts or with a connection
  pooler (PgBouncer), and long-running soak tests. The load test ran app, database and load
  generator on a single 4-vCPU machine.
- **Admin analytics scan whole tables** (13–32 ms at this scale). Materialized rollups refreshed on a
  schedule would make them constant-time.
- **Deep feed pages use OFFSET.** Keyset pagination on `(created_at, post_id)` would make every
  page cost the same as page 1.
- **Rejected internships cannot be resubmitted** (one verification per internship by design).
- **Suspending a company does not deactivate its existing postings.** The trigger only blocks new
  activations.
- **No rate limiting on login**, and the demo seed's accounts share one password. Both are fine
  locally and must be addressed before a real deployment.

## Project layout

```
app.py, config.py         app factory; configuration from the environment
models.py                 SQLAlchemy models
queries.py                the SELECTs behind each page (shared with the benchmark)
ledger.py                 chain verifiers (Python re-implementation + SQL wrapper)
routes/                   blueprints: auth, student, mentor, company, admin, feed; utils.py (RBAC, paging)
templates/                Jinja templates (Bootstrap 5)
db/schema.sql             tables, constraints, triggers, ledger functions
db/indexes.sql            secondary indexes
db/seed.sql               local demo data
db/docker/                Postgres init script (least-privilege app role)
scripts/                  verify_chain.py, generate_data.py, benchmark.py, run_loadtest.sh, tamper_demo.py
loadtest/k6.js            k6 scenarios
tests/                    pytest suite (real PostgreSQL)
results/                  measured outputs referenced above
```
