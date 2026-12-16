#!/usr/bin/env python
"""Verify the SkillLedger verification ledger hash chain.

Recomputes every entry hash and checks every previous_hash link, walking the
chain in chain_seq order, and reports the first broken link.

Usage:
    python scripts/verify_chain.py                 # independent Python recompute
    python scripts/verify_chain.py --engine sql    # in-database verify_ledger_chain()
    python scripts/verify_chain.py --engine both --all --json

Reads DATABASE_URL from the environment (or --database-url).
Exit status: 0 if the chain is valid, 1 if it is broken, 2 on usage error.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402

from ledger import verify_chain_python, verify_chain_sql  # noqa: E402


def print_report(name, report, elapsed):
    status = "VALID" if report.is_valid else "BROKEN"
    print(f"[{name}] chain {status}: {report.entries_checked} entries checked in {elapsed:.3f}s")
    if report.head_chain_seq is not None and report.is_valid:
        print(f"[{name}] head: chain_seq={report.head_chain_seq} hash={report.head_hash}")
    if not report.is_valid:
        print(f"[{name}] broken links found: {report.broken_links}")
        for link in report.broken:
            print(f"[{name}]   ledger_id={link.ledger_id} chain_seq={link.chain_seq}: {link.reason}")


def main(argv=None):
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    parser.add_argument("--engine", choices=["python", "sql", "both"], default="python")
    parser.add_argument("--all", action="store_true", help="list every broken link (python engine)")
    parser.add_argument("--json", action="store_true", help="print a JSON summary")
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error("DATABASE_URL is not set")

    engine = create_engine(args.database_url)
    results = {}
    with engine.connect() as conn:
        if args.engine in ("python", "both"):
            t0 = time.perf_counter()
            results["python"] = (verify_chain_python(conn, stop_at_first=not args.all), time.perf_counter() - t0)
        if args.engine in ("sql", "both"):
            t0 = time.perf_counter()
            results["sql"] = (verify_chain_sql(conn), time.perf_counter() - t0)

    if args.json:
        print(json.dumps({name: dict(r.to_dict(), seconds=round(t, 4)) for name, (r, t) in results.items()},
                         indent=2, default=str))
    else:
        for name, (report, elapsed) in results.items():
            print_report(name, report, elapsed)

    if len(results) == 2:
        py, sq = results["python"][0], results["sql"][0]
        agree = (py.is_valid == sq.is_valid and
                 (py.first_broken.chain_seq if py.first_broken else None) ==
                 (sq.first_broken.chain_seq if sq.first_broken else None))
        if not agree:
            print("ERROR: python and sql verifiers disagree", file=sys.stderr)
            return 1
    return 0 if all(r.is_valid for r, _ in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
