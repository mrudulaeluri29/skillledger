-- LOCAL DEMO DATA ONLY. Do not load into any shared or public deployment.
--
-- Every demo account below uses the password: demo-password
--   admin@demo.skillledger.local      (Admin)
--   mentor@demo.skillledger.local     (Mentor)
--   mentor2@demo.skillledger.local    (Mentor)
--   student@demo.skillledger.local    (Student, has a mentor)
--   student2@demo.skillledger.local   (Student, has a mentor)
--   student3@demo.skillledger.local   (Student, no mentor yet)
--   company@demo.skillledger.local    (Company, verified)
--   pending@demo.skillledger.local    (Company, awaiting verification)
--
-- Decisions are made with UPDATE verification ..., so the ledger entries are
-- produced by the same triggers the app uses.
SET search_path = skillledger;

BEGIN;

INSERT INTO administrator (name, email, password_hash, role) VALUES
  ('Demo Admin', 'admin@demo.skillledger.local', 'scrypt:32768:8:1$8Gh7nJVuE6Y2hqlS$3cfd6c277f482f17b4276bd67157d6ea3862b165df5191bd47990f4bdc23a53a73a22b6d3d2d38be867d629887425468737f24d953fae767177ed98a781deeba', 'ADMIN');

INSERT INTO mentor (name, email, password_hash, department, designation, role) VALUES
  ('Dr. Ada Rivera', 'mentor@demo.skillledger.local', 'scrypt:32768:8:1$8Gh7nJVuE6Y2hqlS$3cfd6c277f482f17b4276bd67157d6ea3862b165df5191bd47990f4bdc23a53a73a22b6d3d2d38be867d629887425468737f24d953fae767177ed98a781deeba', 'Computer Science', 'Associate Professor', 'MENTOR'),
  ('Dr. Sam Okafor', 'mentor2@demo.skillledger.local', 'scrypt:32768:8:1$8Gh7nJVuE6Y2hqlS$3cfd6c277f482f17b4276bd67157d6ea3862b165df5191bd47990f4bdc23a53a73a22b6d3d2d38be867d629887425468737f24d953fae767177ed98a781deeba', 'Information Systems', 'Professor', 'MENTOR');

INSERT INTO student (name, email, password_hash, major, year, department, role, mentor_id) VALUES
  ('Priya Shah',  'student@demo.skillledger.local',  'scrypt:32768:8:1$8Gh7nJVuE6Y2hqlS$3cfd6c277f482f17b4276bd67157d6ea3862b165df5191bd47990f4bdc23a53a73a22b6d3d2d38be867d629887425468737f24d953fae767177ed98a781deeba', 'Computer Science', 3, 'Computer Science', 'STUDENT',
     (SELECT mentor_id FROM mentor WHERE email = 'mentor@demo.skillledger.local')),
  ('Leo Martins', 'student2@demo.skillledger.local', 'scrypt:32768:8:1$8Gh7nJVuE6Y2hqlS$3cfd6c277f482f17b4276bd67157d6ea3862b165df5191bd47990f4bdc23a53a73a22b6d3d2d38be867d629887425468737f24d953fae767177ed98a781deeba', 'Information Systems', 4, 'Information Systems', 'STUDENT',
     (SELECT mentor_id FROM mentor WHERE email = 'mentor@demo.skillledger.local')),
  ('Mia Chen',    'student3@demo.skillledger.local', 'scrypt:32768:8:1$8Gh7nJVuE6Y2hqlS$3cfd6c277f482f17b4276bd67157d6ea3862b165df5191bd47990f4bdc23a53a73a22b6d3d2d38be867d629887425468737f24d953fae767177ed98a781deeba', 'Data Science', 2, 'Data Science', 'STUDENT', NULL);

INSERT INTO company (name, email, password_hash, industry, verified_status) VALUES
  ('Demo Analytics Co', 'company@demo.skillledger.local', 'scrypt:32768:8:1$8Gh7nJVuE6Y2hqlS$3cfd6c277f482f17b4276bd67157d6ea3862b165df5191bd47990f4bdc23a53a73a22b6d3d2d38be867d629887425468737f24d953fae767177ed98a781deeba', 'Analytics', 'Verified'),
  ('Pending Startup',   'pending@demo.skillledger.local', 'scrypt:32768:8:1$8Gh7nJVuE6Y2hqlS$3cfd6c277f482f17b4276bd67157d6ea3862b165df5191bd47990f4bdc23a53a73a22b6d3d2d38be867d629887425468737f24d953fae767177ed98a781deeba', 'EdTech', 'Pending');

INSERT INTO skill (skill_name, category) VALUES
  ('Python', 'Technical'), ('JavaScript', 'Technical'), ('React', 'Technical'),
  ('Node.js', 'Technical'), ('SQL', 'Technical'), ('Machine Learning', 'Technical'),
  ('Data Analysis', 'Technical'), ('Communication', 'Soft'), ('Teamwork', 'Soft'),
  ('Leadership', 'Soft'), ('Problem Solving', 'Soft'), ('Project Management', 'Soft');

INSERT INTO student_skill (student_id, skill_id, proficiency_level)
SELECT s.student_id, k.skill_id, 3
  FROM student s CROSS JOIN skill k
 WHERE s.email = 'student@demo.skillledger.local' AND k.skill_name IN ('Python', 'SQL', 'Communication');

INSERT INTO internship (student_id, organization, position, start_date, end_date, description, status)
SELECT student_id, v.org, v.pos, v.s::date, v.e::date, v.d, 'Draft'
  FROM student,
       (VALUES ('Northwind Labs', 'Data Engineering Intern', '2025-06-01', '2025-08-15', 'Built ETL pipelines in Python and SQL.'),
               ('Contoso Health', 'Software Engineering Intern', '2025-01-10', '2025-05-01', 'Worked on a React patient portal.'),
               ('Fabrikam', 'ML Research Intern', '2026-01-05', '2026-04-30', 'Draft: not yet submitted.')) AS v(org, pos, s, e, d)
 WHERE email = 'student@demo.skillledger.local';

INSERT INTO internship (student_id, organization, position, start_date, end_date, description, status)
SELECT student_id, 'Tailspin Toys', 'Product Analyst Intern', '2025-05-15', '2025-08-01', 'Dashboards and A/B test analysis.', 'Draft'
  FROM student WHERE email = 'student2@demo.skillledger.local';

-- Submit three internships (creates Pending verifications) ...
INSERT INTO verification (internship_id, mentor_id, status)
SELECT i.internship_id, s.mentor_id, 'Pending'
  FROM internship i JOIN student s USING (student_id)
 WHERE i.organization IN ('Northwind Labs', 'Contoso Health', 'Tailspin Toys');

-- ... and decide two of them. Each decision appends one ledger entry.
UPDATE verification SET status = 'Approved', rating = 5, comments = 'Strong, well documented work.'
 WHERE internship_id = (SELECT internship_id FROM internship WHERE organization = 'Northwind Labs');
UPDATE verification SET status = 'Rejected', comments = 'Please attach an offer letter or certificate.'
 WHERE internship_id = (SELECT internship_id FROM internship WHERE organization = 'Contoso Health');

INSERT INTO certificate (internship_id, file_link, issue_date, certificate_type, issuer)
SELECT internship_id, 'https://example.com/certificates/northwind.pdf', '2025-08-20', 'Completion', 'Northwind Labs'
  FROM internship WHERE organization = 'Northwind Labs';

INSERT INTO internship_posting (company_id, title, description, location, duration, application_deadline, is_active)
SELECT company_id, v.t, v.d, v.l, v.du, v.dl::date, TRUE
  FROM company,
       (VALUES ('Data Analyst Intern', 'Analyze product usage data with SQL and Python.', 'Remote', '12 weeks', '2027-03-01'),
               ('Backend Engineering Intern', 'Build Flask and PostgreSQL services.', 'Phoenix, AZ', '10 weeks', '2027-04-15')) AS v(t, d, l, du, dl)
 WHERE email = 'company@demo.skillledger.local';

INSERT INTO application (posting_id, student_id, status, applied_on)
SELECT p.posting_id, s.student_id, 'Applied', now() AT TIME ZONE 'UTC'
  FROM internship_posting p, student s
 WHERE p.title = 'Data Analyst Intern' AND s.email = 'student2@demo.skillledger.local';

INSERT INTO post (internship_id, student_id, content, visibility, created_at)
SELECT i.internship_id, i.student_id,
       'My summer at Northwind Labs: I moved three nightly batch jobs to incremental loads.',
       'Public', now() AT TIME ZONE 'UTC'
  FROM internship i WHERE i.organization = 'Northwind Labs';

INSERT INTO "like" (post_id, student_id, liked_on)
SELECT p.post_id, s.student_id, now() AT TIME ZONE 'UTC'
  FROM post p, student s WHERE s.email = 'student2@demo.skillledger.local';

INSERT INTO comment (post_id, student_id, text, created_at)
SELECT p.post_id, s.student_id, 'Congrats, great write-up!', now() AT TIME ZONE 'UTC'
  FROM post p, student s WHERE s.email = 'student2@demo.skillledger.local';

COMMIT;
