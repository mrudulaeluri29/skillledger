"""The verification ledger: hashing, append-only enforcement, chain verification."""
import datetime as dt

import psycopg2
import pytest
from sqlalchemy import create_engine

from ledger import entry_hash, verify_chain_python, verify_chain_sql
from tests.conftest import connect

CHAIN_LENGTH = 6


@pytest.fixture
def chain(make):
    """CHAIN_LENGTH decisions by two mentors, so the chain spans internships and mentors."""
    mentors = [make.mentor(), make.mentor()]
    for i in range(CHAIN_LENGTH):
        mentor = mentors[i % 2]
        internship = make.internship(make.student(mentor))
        make.decide(make.verification(internship, mentor), 'Approved' if i % 3 else 'Rejected')
    return make.ledger()


@pytest.fixture
def engine(database):
    eng = create_engine(database)
    yield eng
    eng.dispose()


def verify_both(engine):
    with engine.connect() as conn:
        return verify_chain_python(conn), verify_chain_sql(conn)


def tamper(db, sql, params=()):
    """Bypass the append-only triggers the way a superuser could."""
    with db.cursor() as cur:
        cur.execute('SET session_replication_role = replica')
        cur.execute(sql, params)
        cur.execute('SET session_replication_role = DEFAULT')


# --- hashing ---------------------------------------------------------------

def test_one_global_chain_links_every_entry_to_the_previous_one(chain):
    assert [row[1] for row in chain] == list(range(1, CHAIN_LENGTH + 1))
    assert chain[0][6] is None
    for prev, cur in zip(chain, chain[1:]):
        assert cur[6] == prev[5]
    # Entries span different internships and mentors: the chain is global.
    assert len({row[2] for row in chain}) == CHAIN_LENGTH
    assert len({row[3] for row in chain}) == 2


def test_hash_covers_previous_hash_and_canonical_fields(chain):
    for ledger_id, seq, internship_id, mentor_id, action, hash_value, previous_hash, ts in chain:
        assert hash_value == entry_hash(previous_hash, internship_id, mentor_id, action, ts)


def test_python_and_sql_hash_definitions_agree(db):
    ts = dt.datetime(2025, 3, 4, 5, 6, 7, 890123)
    prev = 'a' * 64
    with db.cursor() as cur:
        cur.execute('SELECT ledger_entry_hash(%s, 1, 2, %s, %s), ledger_entry_hash(NULL, 1, 2, %s, %s)',
                    (prev, 'APPROVE', ts, 'APPROVE', ts))
        with_prev, genesis = cur.fetchone()
    assert with_prev == entry_hash(prev, 1, 2, 'APPROVE', ts)
    assert genesis == entry_hash(None, 1, 2, 'APPROVE', ts)
    assert with_prev != genesis


def test_trigger_overwrites_client_supplied_chain_fields(make):
    mentor = make.mentor()
    internship = make.internship(make.student(mentor))
    make.one("INSERT INTO verification_ledger (internship_id, mentor_id, action, hash_value, previous_hash, "
             "chain_seq, \"timestamp\") VALUES (%s, %s, 'CERT_ATTACH', %s, %s, 999, '2000-01-01')",
             (internship, mentor, 'f' * 64, 'e' * 64))
    (row,) = make.ledger()
    assert row[1] == 1 and row[6] is None and row[5] != 'f' * 64
    assert row[7].year != 2000
    assert row[5] == entry_hash(None, internship, mentor, 'CERT_ATTACH', row[7])


# --- append-only -----------------------------------------------------------

@pytest.mark.parametrize('statement', [
    "UPDATE verification_ledger SET action = 'REJECT' WHERE chain_seq = 1",
    "UPDATE verification_ledger SET hash_value = repeat('0', 64)",
    'DELETE FROM verification_ledger WHERE chain_seq = 1',
    'DELETE FROM verification_ledger',
    'DELETE FROM verification_ledger WHERE false',  # even a no-op attempt fails loudly
    'TRUNCATE verification_ledger',
    'TRUNCATE verification_ledger CASCADE',
])
def test_ledger_rejects_update_delete_truncate(db, chain, statement):
    with pytest.raises(psycopg2.errors.InsufficientPrivilege, match='append-only'):
        with db.cursor() as cur:
            cur.execute(statement)
    assert len(chain) == CHAIN_LENGTH


def test_ledger_fk_to_internship_is_restrict(db):
    with db.cursor() as cur:
        cur.execute("SELECT confdeltype FROM pg_constraint WHERE conname = 'fk_vl_internship'")
        assert cur.fetchone()[0] == 'r'


def test_internship_with_ledger_history_cannot_be_deleted(make, chain):
    internship_id = chain[0][2]
    with pytest.raises(psycopg2.Error):
        make.one('DELETE FROM internship WHERE internship_id = %s', (internship_id,))
    assert len(make.ledger()) == CHAIN_LENGTH


def test_restrict_holds_even_when_the_verification_guard_is_bypassed(make, chain):
    """With the verification trigger out of the way, the FK alone still protects history."""
    internship_id = chain[0][2]
    make.one('ALTER TABLE verification DISABLE TRIGGER t_verification_guard_biud')
    try:
        with pytest.raises(psycopg2.errors.ForeignKeyViolation, match="fk_vl_internship"):
            make.one('DELETE FROM internship WHERE internship_id = %s', (internship_id,))
    finally:
        make.one('ALTER TABLE verification ENABLE TRIGGER t_verification_guard_biud')


def test_student_with_ledger_history_cannot_be_deleted(make, chain):
    student_id = make.one('SELECT student_id FROM internship WHERE internship_id = %s', (chain[0][2],))
    with pytest.raises(psycopg2.Error):
        make.one('DELETE FROM student WHERE student_id = %s', (student_id,))


def test_draft_internship_can_be_deleted(make, chain):
    draft = make.internship(make.student())
    make.one('DELETE FROM internship WHERE internship_id = %s', (draft,))
    assert make.one('SELECT count(*) FROM internship WHERE internship_id = %s', (draft,)) == 0


def test_append_refuses_non_read_committed_isolation(database, make):
    mentor = make.mentor()
    verification = make.verification(make.internship(make.student(mentor)), mentor)
    conn = connect(database, autocommit=False)
    try:
        conn.set_session(isolation_level='REPEATABLE READ')
        with pytest.raises(psycopg2.errors.RaiseException, match='READ COMMITTED'):
            with conn.cursor() as cur:
                cur.execute("UPDATE verification SET status = 'Approved', rating = 3 "
                            "WHERE verification_id = %s", (verification,))
    finally:
        conn.rollback()
        conn.close()


def test_fork_is_impossible_even_without_the_lock(db, chain):
    """UNIQUE(previous_hash) rejects a second child of the same entry."""
    with pytest.raises(psycopg2.errors.UniqueViolation):
        tamper(db, "INSERT INTO verification_ledger (chain_seq, internship_id, mentor_id, action, hash_value, "
                   "previous_hash, \"timestamp\") VALUES (%s, %s, %s, 'APPROVE', %s, %s, now())",
               (CHAIN_LENGTH + 1, chain[0][2], chain[0][3], 'b' * 64, chain[2][5]))


# --- verification ----------------------------------------------------------

def test_empty_chain_is_valid(engine, db):
    py, sql = verify_both(engine)
    assert py.is_valid and sql.is_valid
    assert py.entries_checked == sql.entries_checked == 0


def test_clean_chain_verifies(engine, chain):
    py, sql = verify_both(engine)
    assert py.is_valid and sql.is_valid
    assert py.entries_checked == sql.entries_checked == CHAIN_LENGTH
    assert py.head_hash == sql.head_hash == chain[-1][5]
    assert sql.broken_links == 0


@pytest.mark.parametrize('position', range(1, CHAIN_LENGTH + 1))
@pytest.mark.parametrize('column, value', [
    ('action', "CASE action WHEN 'APPROVE' THEN 'REJECT' ELSE 'APPROVE' END"),
    ('mentor_id', 'mentor_id'),  # swapped below to the other mentor
    ('internship_id', 'internship_id'),  # swapped below to another internship
    ('"timestamp"', '"timestamp" - interval \'1 day\''),
])
def test_altering_any_field_of_any_row_is_detected_at_that_row(engine, db, chain, position, column, value):
    row = chain[position - 1]
    if column == 'mentor_id':
        value = str(chain[position % CHAIN_LENGTH][3] if chain[position % CHAIN_LENGTH][3] != row[3]
                    else chain[(position + 1) % CHAIN_LENGTH][3])
    if column == 'internship_id':
        value = str(chain[position % CHAIN_LENGTH][2])
    tamper(db, f'UPDATE verification_ledger SET {column} = {value} WHERE chain_seq = %s', (position,))
    py, sql = verify_both(engine)
    for report in (py, sql):
        assert not report.is_valid
        assert report.first_broken.chain_seq == position
        assert report.first_broken.ledger_id == row[0]
        assert 'recomputed' in report.first_broken.reason


@pytest.mark.parametrize('position', range(1, CHAIN_LENGTH))
def test_rewriting_a_row_and_its_hash_breaks_the_next_link(engine, db, chain, position):
    """An attacker who also recomputes the tampered row's hash breaks the next row's link."""
    row = chain[position - 1]
    new_ts = row[7] - dt.timedelta(days=30)
    new_hash = entry_hash(row[6], row[2], row[3], row[4], new_ts)
    tamper(db, 'UPDATE verification_ledger SET "timestamp" = %s, hash_value = %s WHERE chain_seq = %s',
           (new_ts, new_hash, position))
    py, sql = verify_both(engine)
    for report in (py, sql):
        assert not report.is_valid
        assert report.first_broken.chain_seq == position + 1
        assert f'chain_seq {position}' in report.first_broken.reason


def test_rewriting_the_last_row_is_only_caught_against_a_saved_head(engine, db, chain):
    """Documented limitation: the newest entry has no successor to contradict it.
    Publishing the head hash (shown on /admin/ledger) closes this gap."""
    saved_head = verify_both(engine)[1].head_hash
    row = chain[-1]
    new_hash = entry_hash(row[6], row[2], row[3], 'APPROVE' if row[4] == 'REJECT' else 'REJECT', row[7])
    tamper(db, "UPDATE verification_ledger SET action = CASE action WHEN 'APPROVE' THEN 'REJECT' "
               "ELSE 'APPROVE' END, hash_value = %s WHERE chain_seq = %s", (new_hash, CHAIN_LENGTH))
    py, sql = verify_both(engine)
    assert py.is_valid and sql.is_valid
    assert sql.head_hash != saved_head


@pytest.mark.parametrize('position', range(2, CHAIN_LENGTH))
def test_deleting_a_middle_row_is_detected_at_the_gap(engine, db, chain, position):
    tamper(db, 'DELETE FROM verification_ledger WHERE chain_seq = %s', (position,))
    py, sql = verify_both(engine)
    for report in (py, sql):
        assert not report.is_valid
        assert report.first_broken.chain_seq == position + 1
        assert 'gap' in report.first_broken.reason


def test_deleting_the_first_row_is_detected(engine, db, chain):
    tamper(db, 'DELETE FROM verification_ledger WHERE chain_seq = 1')
    py, sql = verify_both(engine)
    for report in (py, sql):
        assert not report.is_valid and report.first_broken.chain_seq == 2


def test_python_verifier_can_list_every_broken_link(engine, db, chain):
    tamper(db, "UPDATE verification_ledger SET action = 'CERT_ATTACH' WHERE chain_seq IN (2, 5)")
    with engine.connect() as conn:
        report = verify_chain_python(conn, stop_at_first=False)
    assert [b.chain_seq for b in report.broken] == [2, 5]
    assert verify_both(engine)[1].broken_links == 2
