#!/usr/bin/env python
"""Show the ledger catching tampering, on a throwaway database.

1. Create a scratch database from db/schema.sql + db/seed.sql and make a few
   more decisions (each appends a ledger entry through the triggers).
2. Verify the chain: valid.
3. Try to edit a ledger row the normal way: the database refuses.
4. Tamper as a superuser who bypasses triggers (session_replication_role =
   replica): flip one entry's action from APPROVE to REJECT.
5. Verify again: the verifier reports the exact row.
6. Drop the scratch database.

Usage:
    python scripts/tamper_demo.py --server-url postgresql://postgres:postgres@localhost:5432/postgres
The role must be a superuser (step 4 needs it; that is the point).
"""
import argparse
import os
import sys
from urllib.parse import urlsplit, urlunsplit

import psycopg2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scripts import verify_chain  # noqa: E402

DB = 'skillledger_tamper_demo'


def banner(text):
    print(f'\n$ {text}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--server-url', default='postgresql://postgres:postgres@localhost:5432/postgres')
    args = parser.parse_args(argv)

    server = psycopg2.connect(args.server_url)
    server.autocommit = True
    server.cursor().execute(f'DROP DATABASE IF EXISTS {DB} WITH (FORCE)')
    server.cursor().execute(f'CREATE DATABASE {DB}')
    url = urlunsplit(urlsplit(args.server_url)._replace(path=f'/{DB}'))
    try:
        conn = psycopg2.connect(url)
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute(open(os.path.join(ROOT, 'db', 'schema.sql')).read())
        cur.execute(open(os.path.join(ROOT, 'db', 'indexes.sql')).read())
        cur.execute(open(os.path.join(ROOT, 'db', 'seed.sql')).read())
        cur.execute('SET search_path = skillledger')
        # Three more decisions on fresh internships, so the chain has 5 entries.
        cur.execute("""
            WITH s AS (SELECT student_id, mentor_id FROM student WHERE email = 'student2@demo.skillledger.local'),
                 i AS (INSERT INTO internship (student_id, organization, position, start_date, end_date)
                       SELECT student_id, 'Org ' || g, 'Intern', '2025-01-01', '2025-03-01'
                         FROM s, generate_series(1, 3) g RETURNING internship_id)
            INSERT INTO verification (internship_id, mentor_id, status)
            SELECT i.internship_id, s.mentor_id, 'Pending' FROM i, s""")
        cur.execute("UPDATE verification SET status = 'Approved', rating = 4 "
                    "WHERE status = 'Pending' AND internship_id IN "
                    "(SELECT internship_id FROM internship WHERE organization LIKE 'Org %')")

        banner('python scripts/verify_chain.py --engine both')
        verify_chain.main(['--database-url', url, '--engine', 'both'])

        banner("psql -c \"UPDATE skillledger.verification_ledger SET action = 'REJECT' WHERE chain_seq = 3\"")
        try:
            cur.execute("UPDATE verification_ledger SET action = 'REJECT' WHERE chain_seq = 3")
        except psycopg2.Error as e:
            print(f'ERROR:  {e.pgerror.splitlines()[0].removeprefix("ERROR:  ")}')

        banner('# as a superuser, bypassing triggers:')
        print("SET session_replication_role = replica;")
        print("UPDATE skillledger.verification_ledger SET action = 'REJECT' WHERE chain_seq = 3;")
        cur.execute('SET session_replication_role = replica')
        cur.execute("UPDATE verification_ledger SET action = 'REJECT' WHERE chain_seq = 3")
        print(f'UPDATE {cur.rowcount}')
        cur.execute('SET session_replication_role = DEFAULT')

        banner('python scripts/verify_chain.py --engine both --all')
        code = verify_chain.main(['--database-url', url, '--engine', 'both', '--all'])
        print(f'(exit status {code})')
        conn.close()
    finally:
        server.cursor().execute(f'DROP DATABASE IF EXISTS {DB} WITH (FORCE)')
        server.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
