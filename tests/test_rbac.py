"""Every role against every protected route.

Expected outcomes:
  anonymous         -> 302 redirect to /login
  wrong role        -> 403
  allowed role      -> 200 for GET; for POST, anything except 403 or a login redirect

test_matrix_covers_every_route fails if a new route is added without an
entry here, so access control cannot be forgotten.
"""
import pytest

ROLES = ['anonymous', 'student', 'mentor', 'admin', 'company']
ANY_USER = {'student', 'mentor', 'admin', 'company'}

PUBLIC_ENDPOINTS = {'static', 'auth.index', 'auth.login', 'auth.register', 'auth.healthz'}

# (endpoint, method, url template, allowed roles, form data)
ROUTES = [
    ('auth.logout', 'POST', '/logout', ANY_USER, {}),

    ('student.dashboard', 'GET', '/student/dashboard', {'student'}, None),
    ('student.internships', 'GET', '/student/internships', {'student'}, None),
    ('student.add_internship', 'GET', '/student/internship/add', {'student'}, None),
    ('student.view_internship', 'GET', '/student/internship/{draft}', {'student'}, None),
    ('student.delete_internship', 'POST', '/student/internship/{draft}/delete', {'student'}, {}),
    ('student.submit_internship', 'POST', '/student/internship/{draft}/submit', {'student'}, {}),
    ('student.add_certificate', 'POST', '/student/internship/{draft}/certificate', {'student'},
     {'file_link': 'https://example.com/c.pdf', 'issue_date': '2025-01-01'}),
    ('student.skills', 'GET', '/student/skills', {'student'}, None),
    ('student.add_skill', 'POST', '/student/skills/add', {'student'}, {'skill_id': '{skill}'}),
    ('student.remove_skill', 'POST', '/student/skills/remove/{skill}', {'student'}, {}),
    ('student.view_postings', 'GET', '/student/postings', {'student'}, None),
    ('student.apply_posting', 'POST', '/student/posting/{posting}/apply', {'student'}, {}),
    ('student.applications', 'GET', '/student/applications', {'student'}, None),

    ('mentor.dashboard', 'GET', '/mentor/dashboard', {'mentor'}, None),
    ('mentor.students', 'GET', '/mentor/students', {'mentor'}, None),
    ('mentor.verifications', 'GET', '/mentor/verifications', {'mentor'}, None),
    ('mentor.view_verification', 'GET', '/mentor/verification/{pending_verification}', {'mentor'}, None),
    ('mentor.approve_verification', 'POST', '/mentor/verification/{pending_verification}/approve', {'mentor'},
     {'rating': '4'}),
    ('mentor.reject_verification', 'POST', '/mentor/verification/{pending_verification}/reject', {'mentor'}, {}),

    ('admin.dashboard', 'GET', '/admin/dashboard', {'admin'}, None),
    ('admin.analytics', 'GET', '/admin/analytics', {'admin'}, None),
    ('admin.students', 'GET', '/admin/students', {'admin'}, None),
    ('admin.mentors', 'GET', '/admin/mentors', {'admin'}, None),
    ('admin.add_mentor', 'GET', '/admin/mentor/add', {'admin'}, None),
    ('admin.assign_mentor', 'POST', '/admin/student/{student}/assign_mentor', {'admin'}, {'mentor_id': '{mentor}'}),
    ('admin.companies', 'GET', '/admin/companies', {'admin'}, None),
    ('admin.verify_company', 'POST', '/admin/company/{pending_company}/verify', {'admin'}, {'status': 'Verified'}),
    ('admin.skills', 'GET', '/admin/skills', {'admin'}, None),
    ('admin.add_skill', 'POST', '/admin/skill/add', {'admin'}, {'skill_name': 'Go', 'category': 'Technical'}),
    ('admin.ledger', 'GET', '/admin/ledger', {'admin'}, None),

    ('company.dashboard', 'GET', '/company/dashboard', {'company'}, None),
    ('company.postings', 'GET', '/company/postings', {'company'}, None),
    ('company.add_posting', 'GET', '/company/posting/add', {'company'}, None),
    ('company.view_posting', 'GET', '/company/posting/{posting}', {'company'}, None),
    ('company.toggle_posting', 'POST', '/company/posting/{posting}/toggle', {'company'}, {}),
    ('company.applications', 'GET', '/company/applications', {'company'}, None),
    ('company.update_application_status', 'POST', '/company/application/{application}/status', {'company'},
     {'status': 'Interview'}),

    ('feed.index', 'GET', '/feed/', ANY_USER, None),
    ('feed.view_post', 'GET', '/feed/post/{post}', ANY_USER, None),
    ('feed.create_post', 'GET', '/feed/post/create/{verified_internship}', {'student'}, None),
    ('feed.like_post', 'POST', '/feed/post/{post}/like', {'student'}, {}),
    ('feed.add_comment', 'POST', '/feed/post/{post}/comment', {'student'}, {'text': 'Nice'}),
    ('feed.my_posts', 'GET', '/feed/my-posts', {'student'}, None),
]


def test_matrix_covers_every_route(app):
    endpoints = {rule.endpoint for rule in app.url_map.iter_rules()}
    covered = {r[0] for r in ROUTES}
    assert endpoints - PUBLIC_ENDPOINTS == covered


@pytest.mark.parametrize('role', ROLES)
@pytest.mark.parametrize('endpoint, method, url, allowed, form', ROUTES, ids=[r[0] for r in ROUTES])
def test_access(as_role, world, role, endpoint, method, url, allowed, form):
    client = as_role(role)
    url = url.format(**world)
    if method == 'GET':
        resp = client.get(url)
    else:
        data = {k: v.format(**world) for k, v in (form or {}).items()}
        resp = client.post(url, data=data)

    if role == 'anonymous':
        assert resp.status_code == 302
        assert '/login' in resp.location
    elif role in allowed:
        assert resp.status_code != 403
        assert '/login' not in (resp.location or '')
        if method == 'GET':
            assert resp.status_code == 200
        else:
            assert resp.status_code in (200, 302)
    else:
        assert resp.status_code == 403


# --- object-level checks: right role, wrong owner -----------------------------

def test_mentor_cannot_view_or_decide_another_mentors_verification(client, world, make):
    from tests.conftest import login
    login(client, 'other-mentor@test.local', 'MENTOR')
    v = world['pending_verification']
    assert client.get(f'/mentor/verification/{v}').status_code == 403
    assert client.post(f'/mentor/verification/{v}/approve', data={'rating': '5'}).status_code == 403
    assert client.post(f'/mentor/verification/{v}/reject').status_code == 403
    assert make.ledger()[-1][2] != world['pending_internship']


def test_student_cannot_touch_another_students_internship(client, world, make):
    from tests.conftest import login
    login(client, 'other-student@test.local', 'STUDENT')
    draft = world['draft']
    client.post(f'/student/internship/{draft}/delete')
    client.post(f'/student/internship/{draft}/submit')
    assert make.one('SELECT status FROM internship WHERE internship_id = %s', (draft,)) == 'Draft'
    assert client.get(f'/feed/post/create/{world["verified_internship"]}').status_code == 403


def test_company_cannot_manage_another_companys_posting(client, world, make):
    from tests.conftest import login
    other = make.company('Verified', 'other-company@test.local')
    login(client, 'other-company@test.local', 'COMPANY')
    assert other
    assert client.get(f'/company/posting/{world["posting"]}').status_code == 403
    assert client.post(f'/company/posting/{world["posting"]}/toggle').status_code == 403
    assert client.post(f'/company/application/{world["application"]}/status',
                       data={'status': 'Offer'}).status_code == 403
