#!/usr/bin/env python
"""Generate a realistic SkillLedger dataset at a configurable scale.

Defaults: 20,000 students, 300 mentors, 500 companies, 100,000 internships
(each submitted for verification, most of them decided, so the ledger gets one
entry per decision), 5,000 postings, 50,000 applications, 50,000 posts,
200,000 likes. Rows are bulk-loaded with COPY.

Decisions go through the real triggers: verifications are COPYed in as
Pending and then decided with one UPDATE per batch, so every ledger entry is
hashed and chained by the database exactly as in production.

Usage:
    python scripts/generate_data.py --database-url postgresql://... [--scale 1.0] [--reset]

--reset drops and recreates the skillledger schema (DESTROYS existing data).
The run is deterministic for a given --seed. Every generated account uses the
password 'loadtest-password' (local benchmarking only).
"""
import argparse
import io
import json
import os
import random
import sys
import time
from datetime import date, datetime, timedelta

import psycopg2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASSWORD = 'loadtest-password'

DEFAULTS = {
    'students': 20_000,
    'mentors': 300,
    'companies': 500,
    'internships': 100_000,
    'postings': 5_000,
    'applications': 50_000,
    'posts': 50_000,
    'likes': 200_000,
}

FIRST = ['Aarav', 'Maya', 'Liam', 'Sofia', 'Noah', 'Ava', 'Ethan', 'Isabella', 'Lucas', 'Mia', 'Arjun', 'Zara',
         'Mateo', 'Chloe', 'Kai', 'Priya', 'Omar', 'Lena', 'Diego', 'Hana', 'Felix', 'Amara', 'Ravi', 'Nora']
LAST = ['Patel', 'Garcia', 'Nguyen', 'Smith', 'Kim', 'Okafor', 'Rossi', 'Chen', 'Silva', 'Haddad', 'Novak',
        'Ibrahim', 'Tanaka', 'Muller', 'Johnson', 'Reyes', 'Singh', 'Kowalski', 'Ali', 'Brown']
DEPARTMENTS = {
    'Computer Science': ['Computer Science', 'Software Engineering'],
    'Information Systems': ['Information Systems', 'Business Data Analytics'],
    'Electrical Engineering': ['Electrical Engineering', 'Computer Engineering'],
    'Data Science': ['Data Science', 'Statistics'],
    'Business': ['Supply Chain Management', 'Finance'],
}
INDUSTRIES = ['Analytics', 'Cloud', 'FinTech', 'Healthcare', 'E-commerce', 'Logistics', 'EdTech', 'Security',
              'Gaming', 'Energy']
ORG_PARTS = (['North', 'Blue', 'Bright', 'Iron', 'Cedar', 'Quantum', 'Summit', 'Harbor', 'Nova', 'Pioneer'],
             ['wind', 'stone', 'leaf', 'forge', 'grid', 'path', 'spark', 'field', 'works', 'labs'])
POSITIONS = ['Software Engineering Intern', 'Data Analyst Intern', 'ML Research Intern', 'Product Intern',
             'Backend Developer Intern', 'Cloud Engineering Intern', 'Security Analyst Intern',
             'Business Analyst Intern', 'Frontend Developer Intern', 'Supply Chain Intern']
SKILLS = [('Python', 'Technical'), ('Java', 'Technical'), ('JavaScript', 'Technical'), ('TypeScript', 'Technical'),
          ('React', 'Technical'), ('Node.js', 'Technical'), ('SQL', 'Technical'), ('PostgreSQL', 'Technical'),
          ('Machine Learning', 'Technical'), ('Data Analysis', 'Technical'), ('Docker', 'Technical'),
          ('Kubernetes', 'Technical'), ('AWS', 'Technical'), ('Go', 'Technical'), ('C++', 'Technical'),
          ('Tableau', 'Technical'), ('Excel', 'Technical'), ('Git', 'Technical'),
          ('Communication', 'Soft'), ('Teamwork', 'Soft'), ('Leadership', 'Soft'), ('Problem Solving', 'Soft'),
          ('Project Management', 'Soft'), ('Public Speaking', 'Soft'), ('Time Management', 'Soft')]
LOCATIONS = ['Remote', 'Phoenix, AZ', 'Seattle, WA', 'Austin, TX', 'New York, NY', 'San Jose, CA', 'Chicago, IL']
APP_STATUSES = ['Applied'] * 5 + ['UnderReview'] * 3 + ['Interview'] * 2 + ['Offer', 'Rejected', 'Rejected',
                                                                             'Withdrawn']
POST_PHRASES = ['I learned a lot about {s} while working on production systems.',
                'Shipped my first feature to real users using {s}.',
                'Grateful to my team for mentoring me in {s}.',
                'Built an internal dashboard and automated weekly reporting with {s}.',
                'Biggest lesson: write the test before you trust the {s} pipeline.']


def copy_rows(cur, table, columns, rows):
    """COPY rows (an iterable of tuples) into table."""
    buf = io.StringIO()
    for row in rows:
        buf.write('\t'.join(r'\N' if v is None else str(v).replace('\t', ' ').replace('\n', ' ') for v in row))
        buf.write('\n')
    buf.seek(0)
    cur.copy_expert(f'COPY {table} ({", ".join(columns)}) FROM STDIN', buf)


def scaled(n, scale):
    return max(1, int(round(n * scale)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--database-url', default=os.environ.get('DATABASE_URL'))
    parser.add_argument('--scale', type=float, default=1.0, help='multiply every default count')
    for key, value in DEFAULTS.items():
        parser.add_argument(f'--{key}', type=int, default=None, help=f'default {value:,} x scale')
    parser.add_argument('--decided-fraction', type=float, default=0.95,
                        help='share of verifications that are approved or rejected (rest stay Pending)')
    parser.add_argument('--decision-batch', type=int, default=5000)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--reset', action='store_true', help='drop and recreate the schema first')
    parser.add_argument('--no-indexes', action='store_true', help='with --reset, skip db/indexes.sql')
    parser.add_argument('--summary', help='write a JSON summary (counts, timings) to this path')
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error('DATABASE_URL is not set')

    counts = {k: getattr(args, k) if getattr(args, k) is not None else scaled(v, args.scale)
              for k, v in DEFAULTS.items()}
    rng = random.Random(args.seed)
    timings = {}
    started = time.perf_counter()

    from werkzeug.security import generate_password_hash
    password_hash = generate_password_hash(PASSWORD)

    conn = psycopg2.connect(args.database_url)
    conn.autocommit = False
    cur = conn.cursor()

    def step(name):
        conn.commit()
        timings[name] = round(time.perf_counter() - step.t0, 2)
        print(f'  {name:<28} {timings[name]:>8.2f}s', flush=True)
        step.t0 = time.perf_counter()
    step.t0 = time.perf_counter()

    if args.reset:
        cur.execute('DROP SCHEMA IF EXISTS skillledger CASCADE')
        cur.execute(open(os.path.join(ROOT, 'db', 'schema.sql')).read())
        if not args.no_indexes:
            cur.execute(open(os.path.join(ROOT, 'db', 'indexes.sql')).read())
        step('reset schema')
    cur.execute('SET search_path = skillledger')
    cur.execute('SELECT count(*) FROM student')
    if cur.fetchone()[0]:
        parser.error('database already has data; use --reset to start from an empty schema')

    print(f'Generating: {json.dumps(counts)}', flush=True)

    # --- people ---------------------------------------------------------------
    copy_rows(cur, 'administrator', ['name', 'email', 'password_hash', 'role'],
              [('Load Test Admin', 'admin@load.skillledger.local', password_hash, 'ADMIN')])
    departments = list(DEPARTMENTS)
    mentor_dept = [departments[i % len(departments)] for i in range(counts['mentors'])]
    copy_rows(cur, 'mentor', ['name', 'email', 'password_hash', 'department', 'designation', 'role'],
              ((f'Dr. {rng.choice(FIRST)} {rng.choice(LAST)}', f'mentor{i + 1}@load.skillledger.local',
                password_hash, mentor_dept[i], rng.choice(['Assistant Professor', 'Associate Professor', 'Professor']),
                'MENTOR') for i in range(counts['mentors'])))
    mentors_by_dept = {d: [i + 1 for i in range(counts['mentors']) if mentor_dept[i] == d] for d in departments}

    student_mentor = []
    student_rows = []
    for i in range(counts['students']):
        dept = rng.choice(departments)
        # ~3% of students have no mentor yet.
        mentor = rng.choice(mentors_by_dept[dept]) if rng.random() > 0.03 else None
        student_mentor.append(mentor)
        student_rows.append((f'{rng.choice(FIRST)} {rng.choice(LAST)}', f'student{i + 1}@load.skillledger.local',
                             password_hash, rng.choice(DEPARTMENTS[dept]), rng.randint(1, 5), dept, 'STUDENT',
                             mentor))
    copy_rows(cur, 'student', ['name', 'email', 'password_hash', 'major', 'year', 'department', 'role', 'mentor_id'],
              student_rows)
    step('people')

    # --- skills -----------------------------------------------------------------
    copy_rows(cur, 'skill', ['skill_name', 'category'], SKILLS)
    weights = [1.0 / (k + 1) for k in range(len(SKILLS))]  # Zipf-like popularity
    student_skill_rows = []
    for s in range(1, counts['students'] + 1):
        for k in set(rng.choices(range(len(SKILLS)), weights=weights, k=rng.randint(2, 6))):
            student_skill_rows.append((s, k + 1, rng.randint(1, 5)))
    copy_rows(cur, 'student_skill', ['student_id', 'skill_id', 'proficiency_level'], student_skill_rows)
    step('skills')

    # --- companies and postings ---------------------------------------------------
    company_status = ['Verified' if rng.random() < 0.85 else rng.choice(['Pending', 'Suspended'])
                      for _ in range(counts['companies'])]
    copy_rows(cur, 'company', ['name', 'email', 'password_hash', 'industry', 'verified_status'],
              ((f'{rng.choice(ORG_PARTS[0])}{rng.choice(ORG_PARTS[1]).title()} {i + 1}',
                f'company{i + 1}@load.skillledger.local', password_hash, rng.choice(INDUSTRIES), company_status[i])
               for i in range(counts['companies'])))
    verified_companies = [i + 1 for i, s in enumerate(company_status) if s == 'Verified']
    today = date(2026, 12, 1)
    posting_rows = []
    for _ in range(counts['postings']):
        company = rng.choice(verified_companies)
        posting_rows.append((company, rng.choice(POSITIONS), 'Work with our team on real projects. ' * 3,
                             rng.choice(LOCATIONS), f'{rng.choice([8, 10, 12, 16])} weeks',
                             today + timedelta(days=rng.randint(-60, 180)), rng.random() < 0.8))
    copy_rows(cur, 'internship_posting', ['company_id', 'title', 'description', 'location', 'duration',
                                          'application_deadline', 'is_active'], posting_rows)
    step('companies and postings')

    pairs = set()
    while len(pairs) < counts['applications']:
        pairs.add((rng.randint(1, counts['postings']), rng.randint(1, counts['students'])))
    base = datetime(2026, 1, 1)
    copy_rows(cur, 'application', ['posting_id', 'student_id', 'status', 'applied_on'],
              ((p, s, rng.choice(APP_STATUSES), base + timedelta(minutes=rng.randint(0, 480_000)))
               for p, s in pairs))
    step('applications')

    # --- internships, verifications, ledger --------------------------------------
    internship_student = []
    internship_rows = []
    mentored = [s for s in range(1, counts['students'] + 1) if student_mentor[s - 1]]
    for _ in range(counts['internships']):
        student = rng.choice(mentored)
        internship_student.append(student)
        start = date(2022, 1, 1) + timedelta(days=rng.randint(0, 1400))
        end = start + timedelta(days=rng.randint(30, 200))
        org = f'{rng.choice(ORG_PARTS[0])}{rng.choice(ORG_PARTS[1])}'
        internship_rows.append((student, org.title(), rng.choice(POSITIONS), start, end,
                                f'Internship at {org.title()}.', 'Draft', 'f'))
    copy_rows(cur, 'internship', ['student_id', 'organization', 'position', 'start_date', 'end_date',
                                  'description', 'status', 'verified'], internship_rows)
    step('internships')

    # Every internship is submitted (Pending) ...
    copy_rows(cur, 'verification', ['internship_id', 'mentor_id', 'status'],
              ((i + 1, student_mentor[internship_student[i] - 1], 'Pending') for i in range(counts['internships'])))
    step('verifications (pending)')

    # ... then most are decided in batches. Each decided row fires the real
    # triggers: internship status sync and a hashed, chained ledger append.
    decided = [i + 1 for i in range(counts['internships']) if rng.random() < args.decided_fraction]
    rng.shuffle(decided)
    cur.execute('CREATE TEMP TABLE decision (internship_id INT PRIMARY KEY, status TEXT, rating INT, comments TEXT)')
    for b in range(0, len(decided), args.decision_batch):
        batch = decided[b:b + args.decision_batch]
        rows = []
        for internship_id in batch:
            approved = rng.random() < 0.8
            rows.append((internship_id, 'Approved' if approved else 'Rejected',
                         rng.choices([3, 4, 5, 2], weights=[3, 5, 4, 1])[0] if approved else None,
                         'Well documented.' if approved else 'Please attach proof of completion.'))
        cur.execute('TRUNCATE decision')
        copy_rows(cur, 'decision', ['internship_id', 'status', 'rating', 'comments'], rows)
        cur.execute('UPDATE verification v SET status = d.status, rating = d.rating, comments = d.comments '
                    'FROM decision d WHERE v.internship_id = d.internship_id')
        conn.commit()
    step('decisions + ledger')

    # --- feed -------------------------------------------------------------------
    cur.execute('SELECT internship_id, student_id FROM internship WHERE verified ORDER BY internship_id')
    verified = cur.fetchall()
    post_rows = []
    feed_start = datetime(2025, 1, 1)
    for _ in range(counts['posts']):
        internship_id, student = rng.choice(verified)
        post_rows.append((internship_id, student, rng.choice(POST_PHRASES).format(s=rng.choice(SKILLS)[0]),
                          rng.choices(['Public', 'Campus', 'Private'], weights=[6, 3, 1])[0],
                          feed_start + timedelta(seconds=rng.randint(0, 60_000_000))))
    copy_rows(cur, 'post', ['internship_id', 'student_id', 'content', 'visibility', 'created_at'], post_rows)
    step('posts')

    like_pairs = set()
    while len(like_pairs) < counts['likes']:
        like_pairs.add((rng.randint(1, counts['posts']), rng.randint(1, counts['students'])))
    copy_rows(cur, '"like"', ['post_id', 'student_id', 'liked_on'],
              ((p, s, feed_start + timedelta(seconds=rng.randint(0, 60_000_000))) for p, s in like_pairs))
    comment_count = counts['posts']  # about one comment per post
    copy_rows(cur, 'comment', ['post_id', 'student_id', 'text', 'created_at'],
              ((rng.randint(1, counts['posts']), rng.randint(1, counts['students']), 'Congrats, great work!',
                feed_start + timedelta(seconds=rng.randint(0, 60_000_000))) for _ in range(comment_count)))
    step('likes and comments')

    cur.execute('ANALYZE')
    step('analyze')

    tables = ['student', 'mentor', 'company', 'skill', 'student_skill', 'internship', 'verification',
              'verification_ledger', 'internship_posting', 'application', 'post', '"like"', 'comment']
    actual = {}
    for t in tables:
        cur.execute(f'SELECT count(*) FROM {t}')
        actual[t.strip('"')] = cur.fetchone()[0]
    cur.execute("SELECT status, count(*) FROM verification GROUP BY status ORDER BY status")
    by_status = dict(cur.fetchall())
    conn.close()

    total = round(time.perf_counter() - started, 2)
    summary = {'requested': counts, 'row_counts': actual, 'verification_status': by_status,
               'timings_seconds': timings, 'total_seconds': total, 'seed': args.seed}
    print(json.dumps(summary, indent=2))
    if args.summary:
        os.makedirs(os.path.dirname(os.path.abspath(args.summary)), exist_ok=True)
        with open(args.summary, 'w') as f:
            json.dump(summary, f, indent=2)
    return 0


if __name__ == '__main__':
    sys.exit(main())
