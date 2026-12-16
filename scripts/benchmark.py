#!/usr/bin/env python
"""Benchmark the queries behind SkillLedger's main pages, with and without indexes.

Each scenario runs the exact statements the route runs (built by queries.py),
through SQLAlchemy, including eager-load follow-up queries and row
materialization. Parameters (mentor, student, company ids) are drawn from a
seeded RNG, so both phases see the same sequence.

Phases:
  before  drop every index defined in db/indexes.sql, ANALYZE, measure
  after   create them again (db/indexes.sql), ANALYZE, measure

The indexes are always restored at the end, even on error.

Outputs:
  results/benchmarks.json          raw numbers and environment
  results/benchmarks.md            markdown table
  results/explain/<phase>/*.txt    EXPLAIN (ANALYZE, BUFFERS) per statement

Usage:
  python scripts/benchmark.py --database-url postgresql://... [--iterations 100]
"""
import argparse
import json
import os
import platform
import random
import re
import signal
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault('SECRET_KEY', 'benchmark')  # models import does not need it; keep config happy

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.dialects import postgresql  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import queries  # noqa: E402

INDEX_FILE = os.path.join(ROOT, 'db', 'indexes.sql')


def index_names():
    return re.findall(r'CREATE INDEX IF NOT EXISTS (\w+)', open(INDEX_FILE).read())


def percentile(values, pct):
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def literal_sql(stmt):
    return str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={'literal_binds': True}))


class Params:
    """Representative ids, sampled once from the dataset."""

    def __init__(self, session, seed):
        rng = random.Random(seed)
        self.rng = rng
        q = lambda sql: [r[0] for r in session.execute(text(sql))]  # noqa: E731
        self.mentors = q('SELECT DISTINCT mentor_id FROM skillledger.verification '
                         "WHERE status = 'Pending' ORDER BY 1")
        self.students = q('SELECT DISTINCT student_id FROM skillledger.internship ORDER BY 1')
        self.companies = q('SELECT DISTINCT p.company_id FROM skillledger.internship_posting p '
                           'JOIN skillledger.application a USING (posting_id) ORDER BY 1')
        if not (self.mentors and self.students and self.companies):
            raise SystemExit('dataset is empty: run scripts/generate_data.py first')

    def mentor(self):
        return self.rng.choice(self.mentors)

    def student(self):
        return self.rng.choice(self.students)

    def company(self):
        return self.rng.choice(self.companies)


def scenarios(params, page_size):
    """name -> (description, function returning a list of statements for one page view)."""
    fetch = page_size + 1  # routes fetch one extra row to detect a next page
    return {
        'mentor_pending_verifications': (
            'Mentor: pending verifications list (GET /mentor/verifications?status=Pending)',
            lambda: [queries.mentor_verifications(params.mentor(), status='Pending', limit=fetch)]),
        'mentor_dashboard': (
            'Mentor: dashboard (assigned students + pending count)',
            lambda: (lambda m: [queries.mentor_students(m), queries.mentor_pending_count(m)])(params.mentor())),
        'student_dashboard': (
            'Student: dashboard (own internships + 5 active postings)',
            lambda: [queries.student_internships(params.student()), queries.active_postings(limit=5)]),
        'company_applications': (
            'Company: applications page (GET /company/applications)',
            lambda: [queries.company_applications(params.company(), limit=51)]),
        'feed_page_1': (
            'Feed: public feed, page 1 (GET /feed/)',
            lambda: [queries.public_feed(limit=fetch, offset=0)]),
        'feed_page_50': (
            'Feed: public feed, page 50 (OFFSET 980)',
            lambda: [queries.public_feed(limit=fetch, offset=49 * page_size)]),
        'admin_dashboard_counts': (
            'Admin: dashboard counters',
            lambda: [queries.admin_dashboard_counts()]),
        'admin_top_skills': (
            'Admin analytics: top skills',
            lambda: [queries.admin_top_skills()]),
        'admin_dept_internships': (
            'Admin analytics: internships per department',
            lambda: [queries.admin_dept_internships()]),
        'admin_mentor_stats': (
            'Admin analytics: verifications per mentor',
            lambda: [queries.admin_mentor_stats()]),
    }


def run_statement(session, stmt):
    result = session.execute(stmt)
    if stmt.is_select and stmt.column_descriptions and len(stmt.column_descriptions) == 1 \
            and stmt.column_descriptions[0].get('entity') is not None:
        return len(result.unique().scalars().all())
    return len(result.unique().all())


def measure(engine, params_seed, iterations, warmup, page_size):
    out = {}
    with Session(engine) as session:
        params = Params(session, params_seed)
        for name, (description, make) in scenarios(params, page_size).items():
            for _ in range(warmup):
                for stmt in make():
                    run_statement(session, stmt)
                session.expunge_all()
            samples = []
            rows = 0
            for _ in range(iterations):
                stmts = make()
                t0 = time.perf_counter()
                for stmt in stmts:
                    rows = run_statement(session, stmt)
                samples.append((time.perf_counter() - t0) * 1000)
                session.expunge_all()
            session.rollback()
            out[name] = {
                'description': description,
                'iterations': iterations,
                'p50_ms': round(percentile(samples, 50), 3),
                'p95_ms': round(percentile(samples, 95), 3),
                'mean_ms': round(statistics.fmean(samples), 3),
                'max_ms': round(max(samples), 3),
                'rows_last_statement': rows,
            }
            print(f'    {name:<32} p50 {out[name]["p50_ms"]:>9.3f} ms   p95 {out[name]["p95_ms"]:>9.3f} ms',
                  flush=True)
    return out


def explain(engine, params_seed, page_size, directory):
    os.makedirs(directory, exist_ok=True)
    summary = {}
    with Session(engine) as session:
        params = Params(session, params_seed)
        for name, (_, make) in scenarios(params, page_size).items():
            chunks = []
            total = 0.0
            for i, stmt in enumerate(make()):
                sql = literal_sql(stmt)
                plan = [r[0] for r in session.execute(text('EXPLAIN (ANALYZE, BUFFERS) ' + sql))]
                m = re.search(r'Execution Time: ([\d.]+) ms', plan[-1])
                total += float(m.group(1)) if m else 0.0
                chunks.append(f'-- statement {i + 1}\n{sql}\n\n' + '\n'.join(plan))
            with open(os.path.join(directory, f'{name}.txt'), 'w') as f:
                f.write('\n\n'.join(chunks) + '\n')
            summary[name] = round(total, 3)
            session.rollback()
    return summary


def set_indexes(engine, present):
    with engine.begin() as conn:
        if present:
            conn.execute(text(open(INDEX_FILE).read()))
        else:
            for name in index_names():
                conn.execute(text(f'DROP INDEX IF EXISTS skillledger.{name}'))
        conn.execute(text('ANALYZE'))


def environment(engine):
    with engine.connect() as conn:
        version = conn.execute(text('SHOW server_version')).scalar()
        settings = {k: conn.execute(text(f'SHOW {k}')).scalar()
                    for k in ('shared_buffers', 'work_mem', 'effective_cache_size', 'random_page_cost')}
        size = conn.execute(text('SELECT pg_size_pretty(pg_database_size(current_database()))')).scalar()
        counts = {t: conn.execute(text(f'SELECT count(*) FROM skillledger.{t}')).scalar()
                  for t in ('student', 'mentor', 'company', 'internship', 'verification', 'verification_ledger',
                            'internship_posting', 'application', 'post', '"like"', 'comment')}
    try:
        commit = subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], cwd=ROOT, text=True).strip()
    except Exception:  # noqa: BLE001
        commit = None
    return {
        'timestamp_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'git_commit': commit,
        'postgres_version': version,
        'postgres_settings': settings,
        'database_size': size,
        'python': platform.python_version(),
        'platform': platform.platform(),
        'cpu_count': os.cpu_count(),
        'row_counts': {k.strip('"'): v for k, v in counts.items()},
    }


def markdown(report):
    lines = [
        '| Query | p50 before (ms) | p95 before (ms) | p50 after (ms) | p95 after (ms) | p50 speedup |',
        '|---|---:|---:|---:|---:|---:|',
    ]
    for name, after in report['results']['after'].items():
        before = report['results']['before'][name]
        speedup = before['p50_ms'] / after['p50_ms'] if after['p50_ms'] else float('nan')
        lines.append(f"| {after['description']} | {before['p50_ms']:.2f} | {before['p95_ms']:.2f} | "
                     f"{after['p50_ms']:.2f} | {after['p95_ms']:.2f} | {speedup:.1f}x |")
    env = report['environment']
    lines += [
        '',
        f"{report['iterations']} timed runs per query after {report['warmup']} warm-up runs; wall time through "
        'SQLAlchemy including eager-load queries and row materialization. '
        f"PostgreSQL {env['postgres_version']}, {env['cpu_count']} CPUs, database size {env['database_size']}, "
        f"commit {env['git_commit']}, {env['timestamp_utc']}.",
    ]
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--database-url', default=os.environ.get('DATABASE_URL'))
    parser.add_argument('--iterations', type=int, default=100)
    parser.add_argument('--warmup', type=int, default=5)
    parser.add_argument('--page-size', type=int, default=20)
    parser.add_argument('--seed', type=int, default=7)
    parser.add_argument('--output', default=os.path.join(ROOT, 'results'))
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error('DATABASE_URL is not set')
    if args.iterations < 50:
        parser.error('use at least 50 iterations')

    # Turn SIGTERM/SIGHUP into an exception so the finally block below still
    # restores the indexes when the run is killed.
    def _terminate(signum, _frame):
        raise SystemExit(f'terminated by signal {signum}; restoring indexes')
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _terminate)

    engine = create_engine(args.database_url)
    report = {'iterations': args.iterations, 'warmup': args.warmup, 'seed': args.seed,
              'indexes': index_names(), 'environment': environment(engine),
              'results': {}, 'explain_execution_ms': {}}
    try:
        for phase, present in (('before', False), ('after', True)):
            print(f'[{phase}] indexes {"present" if present else "dropped"}', flush=True)
            set_indexes(engine, present)
            report['results'][phase] = measure(engine, args.seed, args.iterations, args.warmup, args.page_size)
            report['explain_execution_ms'][phase] = explain(
                engine, args.seed, args.page_size, os.path.join(args.output, 'explain', phase))
    finally:
        set_indexes(engine, True)
        engine.dispose()

    os.makedirs(args.output, exist_ok=True)
    with open(os.path.join(args.output, 'benchmarks.json'), 'w') as f:
        json.dump(report, f, indent=2)
    table = markdown(report)
    with open(os.path.join(args.output, 'benchmarks.md'), 'w') as f:
        f.write(table)
    print('\n' + table)
    return 0


if __name__ == '__main__':
    sys.exit(main())
