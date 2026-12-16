-- Secondary indexes for foreign keys and the columns the app filters and
-- sorts on. Kept separate from schema.sql so scripts/benchmark.py can measure
-- query latency with and without them. Every statement is idempotent.
--
-- Already indexed by constraints in schema.sql (not repeated here):
--   application (posting_id, student_id)   uq_app_unique: serves lookups by posting_id
--   "like" (post_id, student_id)           primary key: serves lookups by post_id
--   student_skill (student_id, skill_id)   primary key
--   verification (internship_id)           unique
--   verification_ledger (chain_seq)        uq_vl_chain_seq: chain order
--   verification_ledger (previous_hash)    uq_vl_previous_hash
SET search_path = skillledger;

-- Mentor dashboard and student list: students assigned to a mentor.
CREATE INDEX IF NOT EXISTS ix_student_mentor_id ON student (mentor_id);

-- Student dashboard / internship list; also FK cascade from student.
CREATE INDEX IF NOT EXISTS ix_internship_student_id ON internship (student_id);

-- Mentor pending verifications: WHERE mentor_id = ? AND status = 'Pending'.
CREATE INDEX IF NOT EXISTS ix_verification_mentor_status ON verification (mentor_id, status);

-- Student applications; FK cascade from student.
CREATE INDEX IF NOT EXISTS ix_application_student_id ON application (student_id);

-- Company postings / company applications; FK cascade from company.
CREATE INDEX IF NOT EXISTS ix_internship_posting_company_id ON internship_posting (company_id);

-- Public feed: ORDER BY created_at DESC LIMIT n.
CREATE INDEX IF NOT EXISTS ix_post_created_at ON post (created_at DESC, post_id DESC);
-- My posts; FK cascades.
CREATE INDEX IF NOT EXISTS ix_post_student_id ON post (student_id);
CREATE INDEX IF NOT EXISTS ix_post_internship_id ON post (internship_id);

-- Comment counts per post; FK cascades.
CREATE INDEX IF NOT EXISTS ix_comment_post_id ON comment (post_id);
CREATE INDEX IF NOT EXISTS ix_comment_student_id ON comment (student_id);

-- FK cascade from student to likes.
CREATE INDEX IF NOT EXISTS ix_like_student_id ON "like" (student_id);

-- Certificates of an internship; FK cascade.
CREATE INDEX IF NOT EXISTS ix_certificate_internship_id ON certificate (internship_id);

-- Skill analytics; FK cascade from skill.
CREATE INDEX IF NOT EXISTS ix_student_skill_skill_id ON student_skill (skill_id);

-- Ledger history of one internship, in chain order; FK RESTRICT checks.
CREATE INDEX IF NOT EXISTS ix_vl_internship_chain ON verification_ledger (internship_id, chain_seq);
CREATE INDEX IF NOT EXISTS ix_vl_mentor_id ON verification_ledger (mentor_id);
