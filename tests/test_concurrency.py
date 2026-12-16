"""Concurrent approvals must produce one linear chain with no forks."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine

from ledger import verify_chain_python, verify_chain_sql
from tests.conftest import connect, login

WORKERS = 64


def assert_single_linear_chain(make, expected_entries, database):
    rows = make.ledger()
    assert len(rows) == expected_entries
    assert [r[1] for r in rows] == list(range(1, expected_entries + 1)), 'chain_seq has gaps or duplicates'
    previous_hashes = [r[6] for r in rows]
    assert previous_hashes[0] is None
    assert len(set(previous_hashes)) == expected_entries, 'two entries share a parent (fork)'
    for prev, cur in zip(rows, rows[1:]):
        assert cur[6] == prev[5]
    engine = create_engine(database)
    with engine.connect() as conn:
        assert verify_chain_python(conn).is_valid
        assert verify_chain_sql(conn).is_valid
    engine.dispose()


def test_simultaneous_approvals_form_one_linear_chain(database, make):
    mentors = [make.mentor() for _ in range(8)]
    verifications = []
    for i in range(WORKERS):
        mentor = mentors[i % len(mentors)]
        verifications.append(make.verification(make.internship(make.student(mentor)), mentor))

    barrier = threading.Barrier(WORKERS)

    def approve(verification_id):
        conn = connect(database, autocommit=False)
        try:
            barrier.wait()
            with conn.cursor() as cur:
                cur.execute("UPDATE verification SET status = 'Approved', rating = 5 "
                            "WHERE verification_id = %s", (verification_id,))
                # Hold the transaction open to widen the race window: without
                # serialization, other appends would read the same head now.
                cur.execute('SELECT pg_sleep(0.005)')
            conn.commit()
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(approve, verifications))

    assert_single_linear_chain(make, WORKERS, database)


def test_mixed_concurrent_approvals_and_rejections(database, make):
    mentor = make.mentor()
    verifications = [make.verification(make.internship(make.student(mentor)), mentor) for _ in range(WORKERS)]
    barrier = threading.Barrier(WORKERS)

    def decide(args):
        index, verification_id = args
        conn = connect(database, autocommit=False)
        try:
            barrier.wait()
            with conn.cursor() as cur:
                if index % 2:
                    cur.execute("UPDATE verification SET status = 'Approved', rating = 4 "
                                "WHERE verification_id = %s", (verification_id,))
                else:
                    cur.execute("UPDATE verification SET status = 'Rejected' WHERE verification_id = %s",
                                (verification_id,))
            conn.commit()
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(decide, enumerate(verifications)))

    assert_single_linear_chain(make, WORKERS, database)
    actions = [r[4] for r in make.ledger()]
    assert actions.count('APPROVE') == actions.count('REJECT') == WORKERS // 2


def test_rolled_back_approval_leaves_no_trace(database, make):
    mentor = make.mentor()
    a = make.verification(make.internship(make.student(mentor)), mentor)
    b = make.verification(make.internship(make.student(mentor)), mentor)
    conn = connect(database, autocommit=False)
    with conn.cursor() as cur:
        cur.execute("UPDATE verification SET status = 'Approved', rating = 5 WHERE verification_id = %s", (a,))
    conn.rollback()
    conn.close()
    make.decide(b)
    assert_single_linear_chain(make, 1, database)


@pytest.mark.parametrize('requests_per_verification', [2])
def test_concurrent_double_approval_through_the_app_records_one_decision(app, world, make, database,
                                                                       requests_per_verification):
    """Many mentors' requests (and duplicate clicks) hit the real routes at once."""
    count = 12
    mentor_email = 'mentor@test.local'
    verifications = [make.verification(make.internship(world['student']), world['mentor']) for _ in range(count)]
    jobs = [v for v in verifications for _ in range(requests_per_verification)]
    barrier = threading.Barrier(len(jobs))

    def approve(verification_id):
        client = app.test_client()
        assert login(client, mentor_email, 'MENTOR').status_code == 302
        barrier.wait()
        return client.post(f'/mentor/verification/{verification_id}/approve',
                           data={'rating': '4', 'comments': 'ok'}).status_code

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        statuses = list(pool.map(approve, jobs))

    assert set(statuses) == {302}
    # world already holds one decided verification -> 1 + count entries, no duplicates.
    assert_single_linear_chain(make, 1 + count, database)
    decided = [r[2] for r in make.ledger()[1:]]
    assert len(decided) == len(set(decided)) == count
