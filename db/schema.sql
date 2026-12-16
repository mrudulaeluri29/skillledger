-- SkillLedger schema.
--
-- Apply order: db/schema.sql, db/indexes.sql, db/seed.sql
-- Requires PostgreSQL 12+ (uses the built-in sha256() function; no extensions).

CREATE SCHEMA IF NOT EXISTS skillledger;
SET search_path = skillledger;

-- ---------------------------------------------------------------------------
-- Tables
-- ---------------------------------------------------------------------------

CREATE TABLE mentor (
  mentor_id       INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name            VARCHAR(100) NOT NULL,
  email           VARCHAR(255) NOT NULL UNIQUE,
  password_hash   VARCHAR(255) NOT NULL,
  department      VARCHAR(100) NOT NULL,
  designation     VARCHAR(100),
  role            VARCHAR(20)  NOT NULL CHECK (role = 'MENTOR')
);

CREATE TABLE administrator (
  admin_id        INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name            VARCHAR(100) NOT NULL,
  email           VARCHAR(255) NOT NULL UNIQUE,
  password_hash   VARCHAR(255) NOT NULL,
  role            VARCHAR(20)  NOT NULL CHECK (role = 'ADMIN')
);

CREATE TABLE student (
  student_id      INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name            VARCHAR(100) NOT NULL,
  email           VARCHAR(255) NOT NULL UNIQUE,
  password_hash   VARCHAR(255) NOT NULL,
  major           VARCHAR(100) NOT NULL,
  year            INT NOT NULL CHECK (year BETWEEN 1 AND 6),
  department      VARCHAR(100) NOT NULL,
  role            VARCHAR(20)  NOT NULL CHECK (role = 'STUDENT'),
  mentor_id       INT NULL,
  CONSTRAINT fk_student_mentor
    FOREIGN KEY (mentor_id) REFERENCES mentor(mentor_id) ON DELETE SET NULL
);

CREATE TABLE skill (
  skill_id   INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  skill_name VARCHAR(100) NOT NULL UNIQUE,
  category   VARCHAR(50)  NOT NULL
);

CREATE TABLE student_skill (
  student_id         INT NOT NULL,
  skill_id           INT NOT NULL,
  proficiency_level  INT NOT NULL CHECK (proficiency_level BETWEEN 1 AND 5),
  PRIMARY KEY (student_id, skill_id),
  CONSTRAINT fk_ss_student FOREIGN KEY (student_id) REFERENCES student(student_id) ON DELETE CASCADE,
  CONSTRAINT fk_ss_skill   FOREIGN KEY (skill_id)   REFERENCES skill(skill_id)     ON DELETE CASCADE
);

CREATE TABLE internship (
  internship_id  INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  student_id     INT NOT NULL,
  organization   VARCHAR(150) NOT NULL,
  position       VARCHAR(150) NOT NULL,
  start_date     DATE NOT NULL,
  end_date       DATE NOT NULL,
  description    TEXT,
  status         VARCHAR(20) NOT NULL DEFAULT 'Draft'
                 CHECK (status IN ('Draft','Submitted','Verified','Rejected')),
  verified       BOOLEAN NOT NULL DEFAULT FALSE,
  CONSTRAINT ck_internship_dates CHECK (end_date >= start_date),
  CONSTRAINT fk_internship_student
    FOREIGN KEY (student_id) REFERENCES student(student_id) ON DELETE CASCADE
);

-- One verification per internship (UNIQUE internship_id).
CREATE TABLE verification (
  verification_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  internship_id   INT NOT NULL UNIQUE,
  mentor_id       INT NOT NULL,
  status          VARCHAR(20) NOT NULL CHECK (status IN ('Pending','Approved','Rejected')),
  rating          INT CHECK (rating BETWEEN 1 AND 5),
  comments        TEXT,
  verified_on     TIMESTAMP,
  CONSTRAINT fk_verif_internship FOREIGN KEY (internship_id) REFERENCES internship(internship_id) ON DELETE CASCADE,
  CONSTRAINT fk_verif_mentor     FOREIGN KEY (mentor_id)     REFERENCES mentor(mentor_id)         ON DELETE RESTRICT
);

CREATE TABLE certificate (
  certificate_id   INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  internship_id    INT NOT NULL,
  file_link        VARCHAR(500) NOT NULL,
  issue_date       DATE NOT NULL,
  certificate_type VARCHAR(50),
  issuer           VARCHAR(150),
  CONSTRAINT fk_cert_internship
    FOREIGN KEY (internship_id) REFERENCES internship(internship_id) ON DELETE CASCADE
);

-- Verification ledger: one global, append-only hash chain.
--
-- Clients insert only (internship_id, mentor_id, action). The BEFORE INSERT
-- trigger assigns chain_seq, previous_hash, timestamp and hash_value; values
-- supplied by the client for those columns are overwritten.
--
--   hash_value = sha256(previous_hash | internship_id | mentor_id | action | timestamp)
--
-- The internship foreign key is RESTRICT (not CASCADE) so that deleting an
-- internship, or the student who owns it, can never silently erase history.
CREATE TABLE verification_ledger (
  ledger_id     INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  chain_seq     BIGINT NOT NULL,
  internship_id INT NOT NULL,
  mentor_id     INT NOT NULL,
  action        VARCHAR(50) NOT NULL CHECK (action IN ('APPROVE','REJECT','CERT_ATTACH')),
  hash_value    CHAR(64) NOT NULL,
  previous_hash CHAR(64),
  "timestamp"   TIMESTAMP NOT NULL,
  -- A position in the chain can be taken once ...
  CONSTRAINT uq_vl_chain_seq UNIQUE (chain_seq),
  -- ... and an entry can have at most one successor, so the chain cannot fork.
  CONSTRAINT uq_vl_previous_hash UNIQUE (previous_hash),
  -- Only the first entry has no predecessor.
  CONSTRAINT ck_vl_genesis CHECK ((chain_seq = 1) = (previous_hash IS NULL)),
  CONSTRAINT fk_vl_internship FOREIGN KEY (internship_id) REFERENCES internship(internship_id) ON DELETE RESTRICT,
  CONSTRAINT fk_vl_mentor     FOREIGN KEY (mentor_id)     REFERENCES mentor(mentor_id)         ON DELETE RESTRICT
);

CREATE TABLE company (
  company_id      INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name            VARCHAR(150) NOT NULL UNIQUE,
  email           VARCHAR(255) NOT NULL UNIQUE,
  password_hash   VARCHAR(255) NOT NULL,
  industry        VARCHAR(100),
  verified_status VARCHAR(20) NOT NULL CHECK (verified_status IN ('Pending','Verified','Suspended'))
);

CREATE TABLE internship_posting (
  posting_id           INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id           INT NOT NULL,
  title                VARCHAR(150) NOT NULL,
  description          TEXT NOT NULL,
  location             VARCHAR(150),
  duration             VARCHAR(100),
  application_deadline DATE,
  is_active            BOOLEAN NOT NULL DEFAULT TRUE,
  CONSTRAINT fk_post_company FOREIGN KEY (company_id) REFERENCES company(company_id) ON DELETE CASCADE
);

CREATE TABLE application (
  application_id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  posting_id     INT NOT NULL,
  student_id     INT NOT NULL,
  status         VARCHAR(20) NOT NULL CHECK (status IN ('Applied','UnderReview','Interview','Offer','Rejected','Withdrawn')),
  applied_on     TIMESTAMP NOT NULL,
  CONSTRAINT fk_app_posting FOREIGN KEY (posting_id) REFERENCES internship_posting(posting_id) ON DELETE CASCADE,
  CONSTRAINT fk_app_student FOREIGN KEY (student_id) REFERENCES student(student_id) ON DELETE CASCADE,
  CONSTRAINT uq_app_unique UNIQUE (posting_id, student_id)
);

-- Posts are only allowed for the author's own verified internships (trigger below).
CREATE TABLE post (
  post_id       INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  internship_id INT NOT NULL,
  student_id    INT NOT NULL,
  content       TEXT NOT NULL,
  visibility    VARCHAR(20) NOT NULL CHECK (visibility IN ('Public','Campus','Private')),
  created_at    TIMESTAMP NOT NULL,
  CONSTRAINT fk_post_internship FOREIGN KEY (internship_id) REFERENCES internship(internship_id) ON DELETE CASCADE,
  CONSTRAINT fk_post_student    FOREIGN KEY (student_id)    REFERENCES student(student_id)       ON DELETE CASCADE
);

CREATE TABLE comment (
  comment_id  INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  post_id     INT NOT NULL,
  student_id  INT NOT NULL,
  text        TEXT NOT NULL,
  created_at  TIMESTAMP NOT NULL,
  CONSTRAINT fk_comment_post    FOREIGN KEY (post_id)    REFERENCES post(post_id)       ON DELETE CASCADE,
  CONSTRAINT fk_comment_student FOREIGN KEY (student_id) REFERENCES student(student_id) ON DELETE CASCADE
);

CREATE TABLE "like" (
  post_id    INT NOT NULL,
  student_id INT NOT NULL,
  liked_on   TIMESTAMP NOT NULL,
  PRIMARY KEY (post_id, student_id),
  CONSTRAINT fk_like_post    FOREIGN KEY (post_id)    REFERENCES post(post_id)       ON DELETE CASCADE,
  CONSTRAINT fk_like_student FOREIGN KEY (student_id) REFERENCES student(student_id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- Verification: status sync, immutability of decisions, ledger append
-- ---------------------------------------------------------------------------

-- BEFORE: a decided verification (Approved/Rejected) is final; stamp verified_on.
CREATE OR REPLACE FUNCTION trg_verification_guard()
RETURNS TRIGGER AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status IN ('Approved', 'Rejected') THEN
      RAISE EXCEPTION 'verification % is final (%) and cannot be deleted',
        OLD.verification_id, OLD.status;
    END IF;
    RETURN OLD;
  END IF;

  IF TG_OP = 'UPDATE' AND OLD.status IN ('Approved', 'Rejected')
     AND (NEW.status IS DISTINCT FROM OLD.status
          OR NEW.mentor_id IS DISTINCT FROM OLD.mentor_id
          OR NEW.internship_id IS DISTINCT FROM OLD.internship_id
          OR NEW.rating IS DISTINCT FROM OLD.rating) THEN
    RAISE EXCEPTION 'verification % is final (%) and cannot be changed',
      OLD.verification_id, OLD.status;
  END IF;

  IF NEW.status IN ('Approved', 'Rejected') THEN
    NEW.verified_on := COALESCE(NEW.verified_on, (now() AT TIME ZONE 'UTC'));
  ELSE
    NEW.verified_on := NULL;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql SET search_path = skillledger, pg_temp;

CREATE TRIGGER t_verification_guard_biud
BEFORE INSERT OR UPDATE OR DELETE ON verification
FOR EACH ROW EXECUTE FUNCTION trg_verification_guard();

-- AFTER: mirror the decision onto internship.status / internship.verified and,
-- when a decision is first made, append it to the ledger. Doing the append here
-- means no code path can approve or reject without producing a ledger entry.
CREATE OR REPLACE FUNCTION trg_sync_internship_from_verification()
RETURNS TRIGGER AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    -- Only Pending verifications can be deleted (see trg_verification_guard);
    -- the internship goes back to Draft so it can be edited and resubmitted.
    UPDATE internship SET status = 'Draft', verified = FALSE
     WHERE internship_id = OLD.internship_id;
    RETURN NULL;
  END IF;

  IF NEW.status = 'Approved' THEN
    UPDATE internship SET status = 'Verified', verified = TRUE
     WHERE internship_id = NEW.internship_id;
  ELSIF NEW.status = 'Rejected' THEN
    UPDATE internship SET status = 'Rejected', verified = FALSE
     WHERE internship_id = NEW.internship_id;
  ELSE
    UPDATE internship SET status = 'Submitted', verified = FALSE
     WHERE internship_id = NEW.internship_id;
  END IF;

  IF NEW.status IN ('Approved', 'Rejected')
     AND (TG_OP = 'INSERT' OR OLD.status IS DISTINCT FROM NEW.status) THEN
    INSERT INTO verification_ledger (internship_id, mentor_id, action)
    VALUES (NEW.internship_id, NEW.mentor_id,
            CASE NEW.status WHEN 'Approved' THEN 'APPROVE' ELSE 'REJECT' END);
  END IF;
  RETURN NULL;
END;
$$ LANGUAGE plpgsql SET search_path = skillledger, pg_temp;

CREATE TRIGGER t_sync_verification_aiud
AFTER INSERT OR UPDATE OR DELETE ON verification
FOR EACH ROW EXECUTE FUNCTION trg_sync_internship_from_verification();

-- ---------------------------------------------------------------------------
-- Post: only for the author's own verified internship
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION trg_guard_post_on_verified_internship()
RETURNS TRIGGER AS $$
DECLARE
  v_verified BOOLEAN;
  v_student  INT;
BEGIN
  SELECT verified, student_id INTO v_verified, v_student
    FROM internship WHERE internship_id = NEW.internship_id;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Cannot post: internship % does not exist', NEW.internship_id;
  END IF;
  IF v_verified IS NOT TRUE THEN
    RAISE EXCEPTION 'Cannot post: internship % is not verified', NEW.internship_id;
  END IF;
  IF v_student <> NEW.student_id THEN
    RAISE EXCEPTION 'Post student % must own internship %', NEW.student_id, NEW.internship_id;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql SET search_path = skillledger, pg_temp;

CREATE TRIGGER t_post_verified_biu
BEFORE INSERT OR UPDATE ON post
FOR EACH ROW EXECUTE FUNCTION trg_guard_post_on_verified_internship();

-- ---------------------------------------------------------------------------
-- Internship posting: only verified companies may have active postings
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION trg_company_verified_for_active_posting()
RETURNS TRIGGER AS $$
DECLARE
  v_status VARCHAR(20);
BEGIN
  IF NEW.is_active IS TRUE THEN
    SELECT verified_status INTO v_status FROM company WHERE company_id = NEW.company_id;
    IF v_status IS DISTINCT FROM 'Verified' THEN
      RAISE EXCEPTION 'Company % not verified. Active postings not allowed.', NEW.company_id;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql SET search_path = skillledger, pg_temp;

CREATE TRIGGER t_posting_company_chk_biu
BEFORE INSERT OR UPDATE ON internship_posting
FOR EACH ROW EXECUTE FUNCTION trg_company_verified_for_active_posting();

-- ---------------------------------------------------------------------------
-- Verification ledger: hashing, serialization, append-only enforcement
-- ---------------------------------------------------------------------------

-- The canonical entry hash. This is the only place the hash is defined; the
-- insert trigger and the verifier both call it. Field order and formats:
--   previous_hash ('' for the first entry) | internship_id | mentor_id | action |
--   timestamp as YYYY-MM-DDTHH24:MI:SS.US (microseconds, UTC, no zone)
CREATE OR REPLACE FUNCTION ledger_entry_hash(
  p_previous_hash TEXT, p_internship_id INT, p_mentor_id INT, p_action TEXT, p_timestamp TIMESTAMP)
RETURNS CHAR(64) AS $$
  SELECT encode(sha256(convert_to(
    COALESCE(p_previous_hash, '') || '|' ||
    p_internship_id::text || '|' ||
    p_mentor_id::text || '|' ||
    p_action || '|' ||
    to_char(p_timestamp, 'YYYY-MM-DD"T"HH24:MI:SS.US'),
  'UTF8')), 'hex')::char(64);
$$ LANGUAGE sql IMMUTABLE PARALLEL SAFE;

-- Advisory lock key used to serialize ledger appends (arbitrary constant).
CREATE OR REPLACE FUNCTION ledger_lock_key() RETURNS BIGINT AS $$
  SELECT 4207150001::bigint;
$$ LANGUAGE sql IMMUTABLE;

CREATE OR REPLACE FUNCTION trg_verification_ledger_append()
RETURNS TRIGGER AS $$
DECLARE
  v_prev_hash CHAR(64);
  v_prev_seq  BIGINT;
BEGIN
  -- The lock below makes appends one-at-a-time. Under READ COMMITTED each
  -- statement in this function takes a fresh snapshot, so after acquiring the
  -- lock we see the entry committed by the previous holder. Under REPEATABLE
  -- READ / SERIALIZABLE we would read a stale head; refuse instead of forking.
  IF current_setting('transaction_isolation') <> 'read committed' THEN
    RAISE EXCEPTION 'verification_ledger appends require READ COMMITTED isolation (current: %)',
      current_setting('transaction_isolation');
  END IF;

  -- Held until this transaction commits or rolls back.
  PERFORM pg_advisory_xact_lock(ledger_lock_key());

  SELECT hash_value, chain_seq INTO v_prev_hash, v_prev_seq
    FROM verification_ledger
   ORDER BY chain_seq DESC
   LIMIT 1;

  NEW.chain_seq     := COALESCE(v_prev_seq, 0) + 1;
  NEW.previous_hash := v_prev_hash;
  NEW."timestamp"   := (clock_timestamp() AT TIME ZONE 'UTC');
  NEW.hash_value    := ledger_entry_hash(NEW.previous_hash, NEW.internship_id,
                                         NEW.mentor_id, NEW.action, NEW."timestamp");
  RETURN NEW;
END;
$$ LANGUAGE plpgsql SET search_path = skillledger, pg_temp;

CREATE TRIGGER t_vl_append_bi
BEFORE INSERT ON verification_ledger
FOR EACH ROW EXECUTE FUNCTION trg_verification_ledger_append();

-- Any UPDATE, DELETE or TRUNCATE fails loudly (statement level, so even an
-- attempt that matches no rows is rejected).
CREATE OR REPLACE FUNCTION trg_verification_ledger_block()
RETURNS TRIGGER AS $$
BEGIN
  RAISE EXCEPTION 'verification_ledger is append-only: % is not allowed', TG_OP
    USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql SET search_path = skillledger, pg_temp;

CREATE TRIGGER t_vl_block_ud
BEFORE UPDATE OR DELETE ON verification_ledger
FOR EACH STATEMENT EXECUTE FUNCTION trg_verification_ledger_block();

CREATE TRIGGER t_vl_block_truncate
BEFORE TRUNCATE ON verification_ledger
FOR EACH STATEMENT EXECUTE FUNCTION trg_verification_ledger_block();

-- ---------------------------------------------------------------------------
-- Chain verifier: recompute every hash and report the first broken link.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION verify_ledger_chain()
RETURNS TABLE (
  is_valid               BOOLEAN,
  entries_checked        BIGINT,
  broken_links           BIGINT,
  head_chain_seq         BIGINT,
  head_hash              CHAR(64),
  first_broken_ledger_id INT,
  first_broken_chain_seq BIGINT,
  reason                 TEXT
) AS $$
  WITH c AS (
    SELECT ledger_id, chain_seq, hash_value, previous_hash,
           ledger_entry_hash(previous_hash, internship_id, mentor_id, action, "timestamp") AS recomputed,
           lag(hash_value) OVER w AS prev_hash_actual,
           lag(chain_seq)  OVER w AS prev_seq
      FROM verification_ledger
    WINDOW w AS (ORDER BY chain_seq)
  ), checked AS (
    SELECT ledger_id, chain_seq, hash_value,
           CASE
             WHEN prev_seq IS NULL AND chain_seq <> 1
               THEN 'chain does not start at sequence 1 (first entries missing)'
             WHEN prev_seq IS NOT NULL AND chain_seq <> prev_seq + 1
               THEN 'sequence gap after chain_seq ' || prev_seq || ' (entry removed)'
             WHEN previous_hash IS DISTINCT FROM prev_hash_actual
               THEN 'previous_hash does not match the hash of entry chain_seq '
                    || COALESCE(prev_seq::text, '-') || ' (that entry or this link was altered)'
             WHEN hash_value IS DISTINCT FROM recomputed
               THEN 'stored hash does not match recomputed hash (entry fields altered)'
           END AS reason
      FROM c
  ), firstbad AS (
    SELECT ledger_id, chain_seq, reason FROM checked
     WHERE reason IS NOT NULL ORDER BY chain_seq LIMIT 1
  ), head AS (
    SELECT chain_seq, hash_value FROM checked ORDER BY chain_seq DESC LIMIT 1
  )
  SELECT NOT EXISTS (SELECT 1 FROM firstbad),
         (SELECT count(*) FROM checked),
         (SELECT count(*) FROM checked WHERE reason IS NOT NULL),
         (SELECT chain_seq FROM head),
         (SELECT hash_value FROM head),
         (SELECT ledger_id FROM firstbad),
         (SELECT chain_seq FROM firstbad),
         (SELECT reason FROM firstbad);
$$ LANGUAGE sql STABLE SET search_path = skillledger, pg_temp;
