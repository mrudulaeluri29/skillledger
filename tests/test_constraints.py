"""Declarative constraints: uniqueness, date order, value ranges."""
import psycopg2
import pytest


def test_duplicate_application_rejected(make):
    student = make.student()
    posting = make.posting(make.company())
    make.application(posting, student)
    with pytest.raises(psycopg2.errors.UniqueViolation, match='uq_app_unique'):
        make.application(posting, student)


def test_same_student_can_apply_to_different_postings(make):
    student = make.student()
    company = make.company()
    make.application(make.posting(company), student)
    assert make.application(make.posting(company), student) is not None


def test_duplicate_like_rejected(make):
    mentor = make.mentor()
    author = make.student(mentor)
    fan = make.student(mentor)
    post = make.post(make.verified_internship(author, mentor), author)
    make.like(post, fan)
    with pytest.raises(psycopg2.errors.UniqueViolation, match='like_pkey'):
        make.like(post, fan)


def test_one_verification_per_internship(make):
    mentor = make.mentor()
    internship = make.internship(make.student(mentor))
    make.verification(internship, mentor)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        make.verification(internship, mentor)


def test_internship_end_before_start_rejected(make):
    student = make.student()
    with pytest.raises(psycopg2.errors.CheckViolation, match='ck_internship_dates'):
        make.internship(student, start='2025-05-01', end='2025-04-30')


def test_internship_single_day_allowed(make):
    assert make.internship(make.student(), start='2025-05-01', end='2025-05-01') is not None


@pytest.mark.parametrize('rating', [0, 6, -1])
def test_rating_out_of_range_rejected(make, rating):
    mentor = make.mentor()
    verification = make.verification(make.internship(make.student(mentor)), mentor)
    with pytest.raises(psycopg2.errors.CheckViolation, match='rating'):
        make.one("UPDATE verification SET status = 'Approved', rating = %s WHERE verification_id = %s",
                 (rating, verification))
    assert make.ledger() == [], 'a failed approval must not leave a ledger entry'


@pytest.mark.parametrize('rating', [1, 5])
def test_rating_bounds_accepted(make, rating):
    mentor = make.mentor()
    make.decide(make.verification(make.internship(make.student(mentor)), mentor), 'Approved', rating)


@pytest.mark.parametrize('level', [0, 6])
def test_skill_proficiency_out_of_range_rejected(make, level):
    student = make.student()
    skill = make.skill()
    with pytest.raises(psycopg2.errors.CheckViolation):
        make.one('INSERT INTO student_skill (student_id, skill_id, proficiency_level) VALUES (%s, %s, %s)',
                 (student, skill, level))


@pytest.mark.parametrize('year', [0, 7])
def test_student_year_out_of_range_rejected(make, year):
    with pytest.raises(psycopg2.errors.CheckViolation):
        make.one("INSERT INTO student (name, email, password_hash, major, year, department, role) "
                 "VALUES ('x', 'x@test.local', 'h', 'CS', %s, 'CS', 'STUDENT')", (year,))


@pytest.mark.parametrize('table, column, value', [
    ('internship', 'status', 'Approved'),
    ('verification', 'status', 'Done'),
    ('application', 'status', 'Hired'),
    ('company', 'verified_status', 'Maybe'),
])
def test_status_enums_enforced(make, table, column, value):
    mentor = make.mentor()
    student = make.student(mentor)
    internship = make.internship(student)
    verification = make.verification(internship, mentor)
    company = make.company()
    application = make.application(make.posting(company), student)
    ids = {'internship': ('internship_id', internship), 'verification': ('verification_id', verification),
           'application': ('application_id', application), 'company': ('company_id', company)}
    key, ident = ids[table]
    with pytest.raises(psycopg2.errors.CheckViolation):
        make.one(f'UPDATE {table} SET {column} = %s WHERE {key} = %s', (value, ident))


def test_duplicate_emails_rejected_per_role(make):
    make.student(email='dup@test.local')
    with pytest.raises(psycopg2.errors.UniqueViolation):
        make.student(email='dup@test.local')
