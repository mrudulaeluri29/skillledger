// SkillLedger load test: login, student dashboard, public feed, mentor approval.
//
// Requires a dataset from scripts/generate_data.py (accounts
// student<N>@load.skillledger.local / mentor<N>@load.skillledger.local,
// password 'loadtest-password').
//
//   k6 run loadtest/k6.js -e BASE_URL=http://127.0.0.1:5000 --summary-export results/k6-summary.json
//
// Student and login VUs are closed-loop: each sends its next request as soon as
// the previous one returns (no think time), so the results describe throughput
// and latency at saturation. Mentor VUs pause MENTOR_THINK seconds (default
// 0.5) after each approval, like a person reviewing the next request; without
// it they would exhaust the dataset's pending verifications within a minute.
// Tunables (env vars): MENTOR_THINK,
//   BASE_URL, DURATION (default 60s), STUDENT_VUS (40), MENTOR_VUS (10), LOGIN_VUS (5),
//   STUDENTS (20000), MENTORS (300)
import http from 'k6/http';
import { check, fail, sleep } from 'k6';
import { Counter } from 'k6/metrics';

const BASE = __ENV.BASE_URL || 'http://127.0.0.1:5000';
const DURATION = __ENV.DURATION || '60s';
const STUDENTS = parseInt(__ENV.STUDENTS || '20000', 10);
const MENTORS = parseInt(__ENV.MENTORS || '300', 10);
const PASSWORD = 'loadtest-password';

// Approve requests sent. The number actually recorded is read from the ledger
// afterwards (see README): a duplicate is answered with a redirect too.
const approvals = new Counter('approve_requests');

export const options = {
  // Keep each VU's session cookie across iterations (k6 clears it by default,
  // which would silently turn every request after the first into a login page).
  noCookiesReset: true,
  scenarios: {
    student_browse: {
      executor: 'constant-vus', vus: parseInt(__ENV.STUDENT_VUS || '40', 10), duration: DURATION,
      exec: 'studentBrowse',
    },
    mentor_approve: {
      executor: 'constant-vus', vus: parseInt(__ENV.MENTOR_VUS || '10', 10), duration: DURATION,
      exec: 'mentorApprove',
    },
    login: {
      executor: 'constant-vus', vus: parseInt(__ENV.LOGIN_VUS || '5', 10), duration: DURATION,
      exec: 'loginOnly',
    },
  },
  // Thresholds on tagged sub-metrics make k6 report each endpoint separately.
  // They are deliberately loose: this test measures, it does not gate.
  thresholds: {
    'http_req_failed': ['rate<0.01'],
    'http_req_duration{name:login}': ['p(95)<60000'],
    'http_req_duration{name:student_dashboard}': ['p(95)<60000'],
    'http_req_duration{name:feed}': ['p(95)<60000'],
    'http_req_duration{name:mentor_pending}': ['p(95)<60000'],
    'http_req_duration{name:mentor_approve}': ['p(95)<60000'],
    'http_reqs{name:login}': ['count>=0'],
    'http_reqs{name:student_dashboard}': ['count>=0'],
    'http_reqs{name:feed}': ['count>=0'],
    'http_reqs{name:mentor_pending}': ['count>=0'],
    'http_reqs{name:mentor_approve}': ['count>=0'],
  },
};

function csrfFrom(body) {
  const m = /name="csrf_token" value="([^"]+)"/.exec(body || '');
  return m ? m[1] : null;
}

function login(email, role) {
  const page = http.get(`${BASE}/login`, { tags: { name: 'login_form' } });
  const token = csrfFrom(page.body);
  if (!token) fail('no csrf token on /login');
  const res = http.post(`${BASE}/login`, { email, password: PASSWORD, role, csrf_token: token },
    { redirects: 0, tags: { name: 'login' } });
  check(res, { 'login redirects': (r) => r.status === 302 && !r.headers.Location.includes('/login') });
  return res.status === 302;
}

let session = null;  // per-VU state (each VU has its own JS runtime and cookie jar)
let mentorRound = 0;

export function studentBrowse() {
  if (session === null) {
    const n = ((__VU * 7919) % STUDENTS) + 1;
    session = login(`student${n}@load.skillledger.local`, 'STUDENT');
  }
  const dash = http.get(`${BASE}/student/dashboard`, { redirects: 0, tags: { name: 'student_dashboard' } });
  check(dash, { 'dashboard 200': (r) => r.status === 200 && r.body.includes('Welcome') });
  const page = 1 + Math.floor(Math.random() * 3);
  const feed = http.get(`${BASE}/feed/?page=${page}`, { redirects: 0, tags: { name: 'feed' } });
  check(feed, { 'feed 200': (r) => r.status === 200 && r.body.includes('Experience Feed') });
}

export function mentorApprove() {
  if (session === null) {
    // Give each mentor VU its own mentor so approvals rarely collide; move on
    // to another mentor when this one has no pending verifications left.
    const n = ((__VU - 1 + mentorRound * 97) % MENTORS) + 1;
    http.cookieJar().clear(BASE);
    session = login(`mentor${n}@load.skillledger.local`, 'MENTOR');
  }
  const list = http.get(`${BASE}/mentor/verifications?status=Pending`,
    { redirects: 0, tags: { name: 'mentor_pending' } });
  check(list, { 'pending list 200': (r) => r.status === 200 && r.body.includes('Verification Requests') });
  const ids = [...list.body.matchAll(/\/mentor\/verification\/(\d+)"/g)].map((m) => m[1]);
  if (ids.length === 0) {
    session = null;  // this mentor has nothing left; switch to another one
    mentorRound += 1;
    return;
  }
  const id = ids[Math.floor(Math.random() * ids.length)];
  const res = http.post(`${BASE}/mentor/verification/${id}/approve`,
    { rating: String(3 + Math.floor(Math.random() * 3)), comments: 'Load test approval', csrf_token: csrfFrom(list.body) },
    { redirects: 0, tags: { name: 'mentor_approve' } });
  check(res, { 'approve redirects to list': (r) => r.status === 302 && r.headers.Location.endsWith('/mentor/verifications') });
  approvals.add(1);
  sleep(parseFloat(__ENV.MENTOR_THINK || '0.5'));
}

export function loginOnly() {
  const n = Math.floor(Math.random() * STUDENTS) + 1;
  login(`student${n}@load.skillledger.local`, 'STUDENT');
  http.cookieJar().clear(BASE);
}
