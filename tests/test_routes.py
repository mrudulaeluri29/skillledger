"""Route smoke tests per blueprint and end-to-end flows through the app."""
import pytest

from tests.conftest import PASSWORD, login


def page(client, url):
    resp = client.get(url)
    assert resp.status_code == 200, url
    return resp.get_data(as_text=True)


# --- auth -----------------------------------------------------------------

def test_public_pages(client):
    for url in ['/', '/login', '/register']:
        assert client.get(url).status_code == 200
    assert client.get('/healthz').get_json() == {'status': 'ok'}


@pytest.mark.parametrize('role, email, home', [
    ('STUDENT', 'student@test.local', '/student/dashboard'),
    ('MENTOR', 'mentor@test.local', '/mentor/dashboard'),
    ('ADMIN', 'admin@test.local', '/admin/dashboard'),
    ('COMPANY', 'company@test.local', '/company/dashboard'),
])
def test_login_redirects_to_role_home_and_logout(client, world, role, email, home):
    resp = login(client, email, role)
    assert resp.status_code == 302 and resp.location.endswith(home)
    assert client.get('/').location.endswith(home)
    assert client.post('/logout').status_code == 302
    assert client.get(home).status_code == 302


def test_login_wrong_password_or_role(client, world):
    assert login(client, 'student@test.local', 'STUDENT', 'wrong-password').status_code == 401
    assert login(client, 'student@test.local', 'MENTOR').status_code == 401


def test_login_ignores_offsite_next(client, world):
    resp = client.post('/login?next=https://evil.example/phish',
                       data={'email': 'student@test.local', 'password': PASSWORD, 'role': 'STUDENT'})
    assert resp.location.endswith('/student/dashboard')
    client.post('/logout')
    resp = client.post('/login?next=//evil.example',
                       data={'email': 'student@test.local', 'password': PASSWORD, 'role': 'STUDENT'})
    assert 'evil' not in resp.location


def test_login_follows_local_next(client, world):
    resp = client.post('/login?next=/student/skills',
                       data={'email': 'student@test.local', 'password': PASSWORD, 'role': 'STUDENT'})
    assert resp.location.endswith('/student/skills')


def test_register_student_and_company(client, db, make):
    resp = client.post('/register', data={'role': 'STUDENT', 'name': 'New', 'email': 'new@test.local',
                                          'password': 'longenough', 'major': 'CS', 'year': '2',
                                          'department': 'CS'})
    assert resp.status_code == 302
    assert login(client, 'new@test.local', 'STUDENT', 'longenough').status_code == 302
    client.post('/logout')
    client.post('/register', data={'role': 'COMPANY', 'name': 'NewCo', 'email': 'co@test.local',
                                   'password': 'longenough', 'industry': 'Robotics'})
    assert make.one("SELECT verified_status FROM company WHERE email = 'co@test.local'") == 'Pending'


def test_register_rejects_short_password_duplicate_email_and_admin_role(client, world, make):
    assert client.post('/register', data={'role': 'STUDENT', 'name': 'x', 'email': 'x@test.local',
                                          'password': 'short'}).status_code == 400
    client.post('/register', data={'role': 'STUDENT', 'name': 'x', 'email': 'mentor@test.local',
                                   'password': 'longenough', 'major': 'CS', 'year': '2', 'department': 'CS'})
    client.post('/register', data={'role': 'ADMIN', 'name': 'x', 'email': 'evil@test.local',
                                   'password': 'longenough'})
    assert make.one("SELECT count(*) FROM student WHERE email = 'mentor@test.local'") == 0
    assert make.one("SELECT count(*) FROM administrator WHERE email = 'evil@test.local'") == 0


# --- student --------------------------------------------------------------

def test_student_pages(as_role):
    client = as_role('student')
    for url in ['/student/dashboard', '/student/internships', '/student/internship/add', '/student/skills',
                '/student/postings', '/student/applications', '/feed/', '/feed/my-posts']:
        page(client, url)


def test_internship_lifecycle_through_the_app(app, world, make, client):
    login(client, 'student@test.local', 'STUDENT')
    resp = client.post('/student/internship/add', data={
        'organization': 'Acme', 'position': 'Intern', 'start_date': '2025-06-01',
        'end_date': '2025-08-01', 'description': 'Built things'})
    assert resp.status_code == 302
    internship = make.one("SELECT internship_id FROM internship WHERE organization = 'Acme'")
    assert make.one('SELECT status FROM internship WHERE internship_id = %s', (internship,)) == 'Draft'

    client.post(f'/student/internship/{internship}/submit')
    assert make.one('SELECT status FROM internship WHERE internship_id = %s', (internship,)) == 'Submitted'
    verification = make.one('SELECT verification_id FROM verification WHERE internship_id = %s', (internship,))

    # Submitted internships can no longer be deleted.
    client.post(f'/student/internship/{internship}/delete')
    assert make.one('SELECT count(*) FROM internship WHERE internship_id = %s', (internship,)) == 1

    client.post('/logout')
    login(client, 'mentor@test.local', 'MENTOR')
    assert 'Acme' in page(client, '/mentor/verifications?status=Pending')
    client.post(f'/mentor/verification/{verification}/approve', data={'rating': '5', 'comments': 'great'})
    assert make.one('SELECT status FROM internship WHERE internship_id = %s', (internship,)) == 'Verified'
    ledger = make.ledger()
    assert ledger[-1][2] == internship and ledger[-1][4] == 'APPROVE'

    client.post('/logout')
    login(client, 'student@test.local', 'STUDENT')
    client.post(f'/feed/post/create/{internship}', data={'content': 'Loved it', 'visibility': 'Public'})
    assert 'Loved it' in page(client, '/feed/')


def test_student_can_delete_draft_but_not_submitted_or_verified(as_role, world, make):
    client = as_role('student')
    for key in ['pending_internship', 'verified_internship']:
        client.post(f'/student/internship/{world[key]}/delete')
        assert make.one('SELECT count(*) FROM internship WHERE internship_id = %s', (world[key],)) == 1
    client.post(f'/student/internship/{world["draft"]}/delete')
    assert make.one('SELECT count(*) FROM internship WHERE internship_id = %s', (world['draft'],)) == 0


def test_add_internship_validates_dates(as_role, make):
    client = as_role('student')
    resp = client.post('/student/internship/add', data={
        'organization': 'Bad', 'position': 'Intern', 'start_date': '2025-06-01', 'end_date': '2025-05-01'})
    assert resp.status_code == 400
    resp = client.post('/student/internship/add', data={
        'organization': 'Bad', 'position': 'Intern', 'start_date': 'nope', 'end_date': '2025-05-01'})
    assert resp.status_code == 400
    assert make.one("SELECT count(*) FROM internship WHERE organization = 'Bad'") == 0


def test_student_skills_add_update_remove(as_role, world, make):
    client = as_role('student')
    other = make.skill('Rust')
    client.post('/student/skills/add', data={'skill_id': str(other), 'proficiency_level': 'Expert'})
    client.post('/student/skills/add', data={'skill_id': str(other), 'proficiency_level': 'Beginner'})
    assert make.one('SELECT proficiency_level FROM student_skill WHERE skill_id = %s', (other,)) == 1
    client.post(f'/student/skills/remove/{other}')
    assert make.one('SELECT count(*) FROM student_skill WHERE skill_id = %s', (other,)) == 0
    assert client.post('/student/skills/add', data={'skill_id': 'x'}).status_code == 302


def test_apply_twice_creates_one_application(as_role, world, make):
    client = as_role('student')
    for _ in range(2):
        client.post(f'/student/posting/{world["posting"]}/apply')
    assert make.one('SELECT count(*) FROM application WHERE student_id = %s', (world['student'],)) == 1
    assert 'Intern' in page(client, '/student/applications')


def test_postings_are_paginated(as_role, world, make, app):
    for _ in range(app.config['PAGE_SIZE'] + 5):
        make.posting(world['company'])
    client = as_role('student')
    first = page(client, '/student/postings')
    assert 'page=2' in first
    second = page(client, '/student/postings?page=2')
    assert 'page=1' in second and 'page=3' not in second


# --- mentor ---------------------------------------------------------------

def test_mentor_pages(as_role, world):
    client = as_role('mentor')
    for url in ['/mentor/dashboard', '/mentor/students', '/mentor/verifications',
                '/mentor/verifications?status=Approved', f'/mentor/verification/{world["pending_verification"]}']:
        page(client, url)


def test_approve_requires_valid_rating(as_role, world, make):
    client = as_role('mentor')
    for rating in ['', '0', '6', 'x']:
        client.post(f'/mentor/verification/{world["pending_verification"]}/approve', data={'rating': rating})
    assert make.one('SELECT status FROM verification WHERE verification_id = %s',
                    (world['pending_verification'],)) == 'Pending'


def test_double_approval_records_one_ledger_entry(as_role, world, make):
    client = as_role('mentor')
    before = len(make.ledger())
    for _ in range(3):
        client.post(f'/mentor/verification/{world["pending_verification"]}/approve', data={'rating': '3'})
    client.post(f'/mentor/verification/{world["pending_verification"]}/reject')
    assert len(make.ledger()) == before + 1
    assert make.one('SELECT status FROM verification WHERE verification_id = %s',
                    (world['pending_verification'],)) == 'Approved'


def test_reject_flow(as_role, world, make):
    client = as_role('mentor')
    client.post(f'/mentor/verification/{world["pending_verification"]}/reject', data={'comments': 'no proof'})
    assert make.one('SELECT status FROM internship WHERE internship_id = %s',
                    (world['pending_internship'],)) == 'Rejected'
    assert make.ledger()[-1][4] == 'REJECT'


# --- admin ----------------------------------------------------------------

def test_admin_pages(as_role):
    client = as_role('admin')
    for url in ['/admin/dashboard', '/admin/analytics', '/admin/students', '/admin/mentors',
                '/admin/mentor/add', '/admin/companies', '/admin/skills', '/admin/ledger']:
        page(client, url)


def test_admin_ledger_page_reports_valid_then_broken(as_role, world, db):
    client = as_role('admin')
    assert 'data-valid="true"' in page(client, '/admin/ledger')
    with db.cursor() as cur:
        cur.execute('SET session_replication_role = replica')
        cur.execute("UPDATE verification_ledger SET action = 'REJECT' WHERE chain_seq = 1")
        cur.execute('SET session_replication_role = DEFAULT')
    body = page(client, '/admin/ledger')
    assert 'data-valid="false"' in body and 'chain_seq 1' in body


def test_admin_actions(as_role, world, make):
    client = as_role('admin')
    client.post('/admin/mentor/add', data={'name': 'New Mentor', 'email': 'NEW@test.local',
                                           'department': 'CS', 'password': 'longenough'})
    assert make.one("SELECT count(*) FROM mentor WHERE email = 'new@test.local'") == 1
    assert client.post('/admin/mentor/add', data={'name': 'x', 'email': 'x@test.local', 'department': 'CS',
                                                  'password': 'short'}).status_code == 400
    client.post(f'/admin/student/{world["student"]}/assign_mentor', data={'mentor_id': str(world['other_mentor'])})
    assert make.one('SELECT mentor_id FROM student WHERE student_id = %s', (world['student'],)) == world['other_mentor']
    client.post(f'/admin/student/{world["student"]}/assign_mentor', data={'mentor_id': ''})
    assert make.one('SELECT mentor_id FROM student WHERE student_id = %s', (world['student'],)) is None
    client.post(f'/admin/company/{world["pending_company"]}/verify', data={'status': 'Bogus'})
    client.post(f'/admin/company/{world["pending_company"]}/verify', data={'status': 'Verified'})
    assert make.one('SELECT verified_status FROM company WHERE company_id = %s',
                    (world['pending_company'],)) == 'Verified'
    client.post('/admin/skill/add', data={'skill_name': 'Python', 'category': 'Technical'})  # duplicate
    client.post('/admin/skill/add', data={'skill_name': 'Go', 'category': 'Technical'})
    assert make.one('SELECT count(*) FROM skill') == 2


def test_admin_analytics_numbers(as_role, world):
    body = page(as_role('admin'), '/admin/analytics')
    assert 'Python' in body and 'Mentor' in body


# --- company --------------------------------------------------------------

def test_company_pages(as_role, world):
    client = as_role('company')
    for url in ['/company/dashboard', '/company/postings', '/company/posting/add',
                f'/company/posting/{world["posting"]}', '/company/applications']:
        page(client, url)


def test_company_posting_and_application_flow(as_role, world, make):
    client = as_role('company')
    client.post('/company/posting/add', data={'title': 'ML Intern', 'description': 'Models',
                                              'application_deadline': '2027-01-01'})
    assert make.one("SELECT count(*) FROM internship_posting WHERE title = 'ML Intern'") == 1
    client.post(f'/company/posting/{world["posting"]}/toggle')
    assert make.one('SELECT is_active FROM internship_posting WHERE posting_id = %s', (world['posting'],)) is False
    client.post(f'/company/application/{world["application"]}/status', data={'status': 'Hired!'})
    client.post(f'/company/application/{world["application"]}/status', data={'status': 'Offer'})
    assert make.one('SELECT status FROM application WHERE application_id = %s', (world['application'],)) == 'Offer'


def test_unverified_company_cannot_post_or_reactivate(client, world, make):
    posting = make.posting(world['pending_company'], active=False)
    login(client, 'pending-company@test.local', 'COMPANY')
    assert client.get('/company/posting/add').status_code == 302
    client.post(f'/company/posting/{posting}/toggle')
    assert make.one('SELECT is_active FROM internship_posting WHERE posting_id = %s', (posting,)) is False


# --- feed -----------------------------------------------------------------

def test_feed_like_unlike_comment(as_role, world, make):
    client = as_role('student')
    post = world['post']
    client.post(f'/feed/post/{post}/like')
    assert make.one('SELECT count(*) FROM "like" WHERE post_id = %s', (post,)) == 1
    assert 'Unlike' in page(client, f'/feed/post/{post}')
    client.post(f'/feed/post/{post}/like')
    assert make.one('SELECT count(*) FROM "like" WHERE post_id = %s', (post,)) == 0
    client.post(f'/feed/post/{post}/comment', data={'text': '  '})
    client.post(f'/feed/post/{post}/comment', data={'text': 'Congrats'})
    assert make.one('SELECT count(*) FROM comment WHERE post_id = %s', (post,)) == 1
    assert 'Congrats' in page(client, f'/feed/post/{post}')


def test_feed_shows_counts_and_only_public_posts(as_role, world, make):
    make.like(world['post'], world['other_student'])
    private = make.post(world['verified_internship'], world['student'], visibility='Private')
    client = as_role('mentor')
    body = page(client, '/feed/')
    assert '1 likes' in body
    assert f'/feed/post/{private}"' not in body


def test_private_post_visible_only_to_author(client, world, make):
    private = make.post(world['verified_internship'], world['student'], visibility='Private')
    login(client, 'other-student@test.local', 'STUDENT')
    assert client.get(f'/feed/post/{private}').status_code == 404
    assert client.post(f'/feed/post/{private}/like').status_code == 404
    client.post('/logout')
    login(client, 'student@test.local', 'STUDENT')
    assert client.get(f'/feed/post/{private}').status_code == 200


def test_cannot_post_unverified_internship(as_role, world, make):
    client = as_role('student')
    resp = client.get(f'/feed/post/create/{world["draft"]}')
    assert resp.status_code == 302
    client.post(f'/feed/post/create/{world["draft"]}', data={'content': 'sneaky'})
    assert make.one("SELECT count(*) FROM post WHERE content = 'sneaky'") == 0


def test_unknown_ids_return_404(as_role):
    client = as_role('student')
    assert client.get('/student/internship/999999').status_code == 404
    assert client.get('/feed/post/999999').status_code == 404
    assert client.get('/no/such/page').status_code == 404
