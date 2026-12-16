"""Business rules enforced by database triggers."""
import psycopg2
import pytest


def internship_state(make, internship_id):
    with make.conn.cursor() as cur:
        cur.execute('SELECT status, verified FROM internship WHERE internship_id = %s', (internship_id,))
        return cur.fetchone()


# --- status sync from verification -------------------------------------------

def test_new_internship_is_draft(make):
    student = make.student()
    assert internship_state(make, make.internship(student)) == ('Draft', False)


def test_pending_verification_marks_internship_submitted(make):
    mentor = make.mentor()
    internship = make.internship(make.student(mentor))
    make.verification(internship, mentor)
    assert internship_state(make, internship) == ('Submitted', False)


def test_approval_marks_internship_verified(make):
    mentor = make.mentor()
    internship = make.internship(make.student(mentor))
    make.decide(make.verification(internship, mentor), 'Approved')
    assert internship_state(make, internship) == ('Verified', True)


def test_rejection_marks_internship_rejected(make):
    mentor = make.mentor()
    internship = make.internship(make.student(mentor))
    make.decide(make.verification(internship, mentor), 'Rejected')
    assert internship_state(make, internship) == ('Rejected', False)


def test_insert_already_approved_verification_syncs_and_appends_ledger(make):
    mentor = make.mentor()
    internship = make.internship(make.student(mentor))
    make.verification(internship, mentor, status='Approved', rating=5)
    assert internship_state(make, internship) == ('Verified', True)
    assert [row[4] for row in make.ledger()] == ['APPROVE']


def test_verified_on_is_set_on_decision_and_cleared_while_pending(make):
    # Regression: verified_on used to be assigned in an AFTER trigger, where
    # changes to NEW are discarded, so it stayed NULL.
    mentor = make.mentor()
    internship = make.internship(make.student(mentor))
    verification = make.verification(internship, mentor)
    assert make.one('SELECT verified_on FROM verification WHERE verification_id = %s', (verification,)) is None
    make.decide(verification, 'Approved')
    assert make.one('SELECT verified_on FROM verification WHERE verification_id = %s', (verification,)) is not None


@pytest.mark.parametrize('first, second', [('Approved', 'Rejected'), ('Rejected', 'Approved'),
                                           ('Approved', 'Pending'), ('Rejected', 'Pending')])
def test_decided_verification_cannot_change_status(make, first, second):
    mentor = make.mentor()
    verification = make.verification(make.internship(make.student(mentor)), mentor)
    make.decide(verification, first)
    with pytest.raises(psycopg2.errors.RaiseException, match='is final'):
        make.one('UPDATE verification SET status = %s WHERE verification_id = %s', (second, verification))


def test_decided_verification_cannot_be_deleted(make):
    mentor = make.mentor()
    verification = make.verification(make.internship(make.student(mentor)), mentor)
    make.decide(verification, 'Approved')
    with pytest.raises(psycopg2.errors.RaiseException, match='cannot be deleted'):
        make.one('DELETE FROM verification WHERE verification_id = %s', (verification,))


def test_decided_verification_comments_can_still_be_edited(make):
    mentor = make.mentor()
    verification = make.verification(make.internship(make.student(mentor)), mentor)
    make.decide(verification, 'Approved')
    make.one("UPDATE verification SET comments = 'typo fixed' WHERE verification_id = %s", (verification,))
    assert len(make.ledger()) == 1


def test_deleting_pending_verification_returns_internship_to_draft(make):
    mentor = make.mentor()
    internship = make.internship(make.student(mentor))
    verification = make.verification(internship, mentor)
    make.one('DELETE FROM verification WHERE verification_id = %s', (verification,))
    assert internship_state(make, internship) == ('Draft', False)
    assert make.ledger() == []


# --- posts only on own verified internships ----------------------------------

@pytest.mark.parametrize('state', ['Draft', 'Pending', 'Rejected'])
def test_post_blocked_on_unverified_internship(make, state):
    mentor = make.mentor()
    student = make.student(mentor)
    internship = make.internship(student)
    if state != 'Draft':
        verification = make.verification(internship, mentor)
        if state == 'Rejected':
            make.decide(verification, 'Rejected')
    with pytest.raises(psycopg2.errors.RaiseException, match='is not verified'):
        make.post(internship, student)


def test_post_blocked_on_someone_elses_internship(make):
    mentor = make.mentor()
    owner = make.student(mentor)
    intruder = make.student(mentor)
    internship = make.verified_internship(owner, mentor)
    with pytest.raises(psycopg2.errors.RaiseException, match='must own internship'):
        make.post(internship, intruder)


def test_post_cannot_be_moved_to_someone_elses_internship(make):
    mentor = make.mentor()
    owner = make.student(mentor)
    other = make.student(mentor)
    post = make.post(make.verified_internship(owner, mentor), owner)
    with pytest.raises(psycopg2.errors.RaiseException, match='must own internship'):
        make.one('UPDATE post SET student_id = %s WHERE post_id = %s', (other, post))


def test_post_allowed_on_own_verified_internship(make):
    mentor = make.mentor()
    student = make.student(mentor)
    assert make.post(make.verified_internship(student, mentor), student) is not None


def test_post_on_missing_internship_is_rejected(make):
    student = make.student()
    with pytest.raises(psycopg2.errors.RaiseException, match='does not exist'):
        make.post(999999, student)


# --- company verification gate for active postings -------------------------

@pytest.mark.parametrize('status', ['Pending', 'Suspended'])
def test_active_posting_blocked_for_unverified_company(make, status):
    company = make.company(status)
    with pytest.raises(psycopg2.errors.RaiseException, match='not verified'):
        make.posting(company, active=True)


@pytest.mark.parametrize('status', ['Pending', 'Suspended'])
def test_inactive_posting_allowed_for_unverified_company(make, status):
    assert make.posting(make.company(status), active=False) is not None


def test_active_posting_allowed_for_verified_company(make):
    assert make.posting(make.company('Verified'), active=True) is not None


def test_unverified_company_cannot_activate_posting(make):
    posting = make.posting(make.company('Pending'), active=False)
    with pytest.raises(psycopg2.errors.RaiseException, match='not verified'):
        make.one('UPDATE internship_posting SET is_active = TRUE WHERE posting_id = %s', (posting,))
