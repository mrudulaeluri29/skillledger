"""Test fixtures. Every test runs against a real PostgreSQL database.

TEST_DATABASE_URL (default postgresql://postgres:postgres@localhost:5432/skillledger_test)
names a database that is dropped and recreated from db/schema.sql and
db/indexes.sql at the start of the run. The role must be able to create
databases and set session_replication_role (used only to wipe the
append-only ledger between tests).
"""
import os
import pathlib
from urllib.parse import urlsplit, urlunsplit

import psycopg2
import pytest
from werkzeug.security import generate_password_hash

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEST_DATABASE_URL = os.environ.get(
    'TEST_DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/skillledger_test')

# The app reads these at create_app() time.
os.environ['SECRET_KEY'] = 'test-secret-key'
os.environ['DATABASE_URL'] = TEST_DATABASE_URL + '?options=-csearch_path%3Dskillledger'

# A cheap hash keeps login fast in tests; production uses Werkzeug's default.
PASSWORD = 'correct-horse-battery'
PASSWORD_HASH = generate_password_hash(PASSWORD, method='pbkdf2:sha256:1000')

TABLES = ['verification_ledger', '"like"', 'comment', 'post', 'application', 'internship_posting',
          'company', 'certificate', 'verification', 'internship', 'student_skill', 'skill',
          'student', 'administrator', 'mentor']


def _admin_url(url):
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path='/postgres'))


def _db_name(url):
    return urlsplit(url).path.lstrip('/')


@pytest.fixture(scope='session')
def database():
    conn = psycopg2.connect(_admin_url(TEST_DATABASE_URL))
    conn.autocommit = True
    name = _db_name(TEST_DATABASE_URL)
    with conn.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        cur.execute(f'CREATE DATABASE "{name}"')
    conn.close()

    conn = psycopg2.connect(TEST_DATABASE_URL)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute((ROOT / 'db' / 'schema.sql').read_text())
        cur.execute((ROOT / 'db' / 'indexes.sql').read_text())
    conn.close()
    return TEST_DATABASE_URL


def connect(dsn=TEST_DATABASE_URL, autocommit=True):
    conn = psycopg2.connect(dsn, options='-c search_path=skillledger')
    conn.autocommit = autocommit
    return conn


def wipe(conn):
    with conn.cursor() as cur:
        # replica mode skips user triggers, including the ledger's TRUNCATE guard.
        cur.execute('SET session_replication_role = replica')
        cur.execute(f'TRUNCATE {", ".join(TABLES)} RESTART IDENTITY CASCADE')
        cur.execute('SET session_replication_role = DEFAULT')


@pytest.fixture
def db(database):
    """A clean database and an autocommit psycopg2 connection to it."""
    conn = connect(database)
    wipe(conn)
    yield conn
    conn.close()


class Factory:
    """Insert rows with plain SQL so tests exercise the database rules directly."""

    def __init__(self, conn):
        self.conn = conn
        self._n = 0

    def _next(self):
        self._n += 1
        return self._n

    def one(self, sql, params=()):
        with self.conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchone()[0] if cur.description else None

    def mentor(self, email=None):
        n = self._next()
        return self.one(
            "INSERT INTO mentor (name, email, password_hash, department, designation, role) "
            "VALUES (%s, %s, %s, 'Computer Science', 'Professor', 'MENTOR') RETURNING mentor_id",
            (f'Mentor {n}', email or f'mentor{n}@test.local', PASSWORD_HASH))

    def admin(self, email=None):
        n = self._next()
        return self.one(
            "INSERT INTO administrator (name, email, password_hash, role) "
            "VALUES (%s, %s, %s, 'ADMIN') RETURNING admin_id",
            (f'Admin {n}', email or f'admin{n}@test.local', PASSWORD_HASH))

    def student(self, mentor_id=None, email=None):
        n = self._next()
        return self.one(
            "INSERT INTO student (name, email, password_hash, major, year, department, role, mentor_id) "
            "VALUES (%s, %s, %s, 'CS', 2, 'Computer Science', 'STUDENT', %s) RETURNING student_id",
            (f'Student {n}', email or f'student{n}@test.local', PASSWORD_HASH, mentor_id))

    def company(self, status='Verified', email=None):
        n = self._next()
        return self.one(
            "INSERT INTO company (name, email, password_hash, industry, verified_status) "
            "VALUES (%s, %s, %s, 'Software', %s) RETURNING company_id",
            (f'Company {n}', email or f'company{n}@test.local', PASSWORD_HASH, status))

    def internship(self, student_id, start='2025-01-01', end='2025-03-01'):
        return self.one(
            "INSERT INTO internship (student_id, organization, position, start_date, end_date, description, status) "
            "VALUES (%s, 'Org', 'Intern', %s, %s, 'desc', 'Draft') RETURNING internship_id",
            (student_id, start, end))

    def verification(self, internship_id, mentor_id, status='Pending', rating=None):
        return self.one(
            "INSERT INTO verification (internship_id, mentor_id, status, rating) "
            "VALUES (%s, %s, %s, %s) RETURNING verification_id",
            (internship_id, mentor_id, status, rating))

    def decide(self, verification_id, status='Approved', rating=4):
        self.one("UPDATE verification SET status = %s, rating = %s WHERE verification_id = %s",
                 (status, rating if status == 'Approved' else None, verification_id))

    def verified_internship(self, student_id, mentor_id):
        internship_id = self.internship(student_id)
        self.decide(self.verification(internship_id, mentor_id))
        return internship_id

    def posting(self, company_id, active=True):
        return self.one(
            "INSERT INTO internship_posting (company_id, title, description, location, duration, is_active) "
            "VALUES (%s, 'Intern', 'Do things', 'Remote', '10 weeks', %s) RETURNING posting_id",
            (company_id, active))

    def application(self, posting_id, student_id, status='Applied'):
        return self.one(
            "INSERT INTO application (posting_id, student_id, status, applied_on) "
            "VALUES (%s, %s, %s, now()) RETURNING application_id",
            (posting_id, student_id, status))

    def post(self, internship_id, student_id, visibility='Public'):
        return self.one(
            "INSERT INTO post (internship_id, student_id, content, visibility, created_at) "
            "VALUES (%s, %s, 'Great internship', %s, now()) RETURNING post_id",
            (internship_id, student_id, visibility))

    def like(self, post_id, student_id):
        self.one('INSERT INTO "like" (post_id, student_id, liked_on) VALUES (%s, %s, now())',
                 (post_id, student_id))

    def skill(self, name=None):
        n = self._next()
        return self.one("INSERT INTO skill (skill_name, category) VALUES (%s, 'Technical') RETURNING skill_id",
                        (name or f'Skill {n}',))

    def ledger(self):
        with self.conn.cursor() as cur:
            cur.execute('SELECT ledger_id, chain_seq, internship_id, mentor_id, action, hash_value, '
                        'previous_hash, "timestamp" FROM verification_ledger ORDER BY chain_seq')
            return cur.fetchall()


@pytest.fixture
def make(db):
    return Factory(db)


@pytest.fixture
def app(database):
    from app import create_app
    from models import db as sa_db
    app = create_app({'TESTING': True, 'WTF_CSRF_ENABLED': False})
    yield app
    with app.app_context():
        sa_db.session.remove()
        sa_db.engine.dispose()


@pytest.fixture
def client(app, db):
    return app.test_client()


def login(client, email, role, password=PASSWORD):
    return client.post('/login', data={'email': email, 'password': password, 'role': role})


@pytest.fixture
def world(make):
    """One of everything, with known emails, for route and RBAC tests."""
    w = {}
    w['mentor'] = make.mentor('mentor@test.local')
    w['other_mentor'] = make.mentor('other-mentor@test.local')
    w['admin'] = make.admin('admin@test.local')
    w['student'] = make.student(w['mentor'], 'student@test.local')
    w['other_student'] = make.student(w['mentor'], 'other-student@test.local')
    w['company'] = make.company('Verified', 'company@test.local')
    w['pending_company'] = make.company('Pending', 'pending-company@test.local')
    w['draft'] = make.internship(w['student'])
    w['pending_internship'] = make.internship(w['student'])
    w['pending_verification'] = make.verification(w['pending_internship'], w['mentor'])
    w['verified_internship'] = make.verified_internship(w['student'], w['mentor'])
    w['post'] = make.post(w['verified_internship'], w['student'])
    w['posting'] = make.posting(w['company'])
    w['application'] = make.application(w['posting'], w['other_student'])
    w['skill'] = make.skill('Python')
    make.one('INSERT INTO student_skill (student_id, skill_id, proficiency_level) VALUES (%s, %s, 3)',
             (w['student'], w['skill']))
    return w


ROLE_LOGIN = {
    'student': ('student@test.local', 'STUDENT'),
    'mentor': ('mentor@test.local', 'MENTOR'),
    'admin': ('admin@test.local', 'ADMIN'),
    'company': ('company@test.local', 'COMPANY'),
}


@pytest.fixture
def as_role(client, world):
    """Return a client logged in as the given role (or anonymous)."""
    def _as(role):
        if role != 'anonymous':
            email, form_role = ROLE_LOGIN[role]
            resp = login(client, email, form_role)
            assert resp.status_code == 302, f'login failed for {role}'
        return client
    return _as
