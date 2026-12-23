-- Documentation: security_log.md
-- CENTRAL database: the security log, protection of all logs, and how long they are kept (PostgreSQL 15+)
-- Run after guests.sql, as the owner of the tables. Set app.actor_id first: the settings row is stamped.
--
-- MCFFS 2026:11, 4 kap. 21 § (NIS2 in Sweden): log sign-ins, refused attempts, use of admin rights, changes and
-- look-ups of protected data; protect the log; keep it as long as an investigation may need it.
-- web/sisal_web/seclog.py follows the same rules and computes the same hashes.
BEGIN;

------------------------------------------------------------------- Setting
CREATE TABLE log_policy (                              -- exactly one row
  id               boolean  PRIMARY KEY DEFAULT true CHECK (id),
  retention_months smallint NOT NULL DEFAULT 12 CHECK (retention_months BETWEEN 6 AND 120),
  hold_months      smallint,                           -- the longer time before it was shortened,
  hold_until       timestamptz,                        -- which still counts until then
  CHECK ((hold_months IS NULL) = (hold_until IS NULL))
);

-- The time that counts now
CREATE FUNCTION log_months() RETURNS int LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN now() < hold_until THEN greatest(retention_months, hold_months) ELSE retention_months END FROM log_policy;
$$;

-- A shorter time deletes nothing for 30 days, so that a hijacked admin account cannot wipe its traces by lowering it
CREATE FUNCTION hold_retention() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NEW.retention_months < OLD.retention_months THEN
    NEW.hold_months := greatest(OLD.retention_months, log_months());
    NEW.hold_until  := now() + interval '30 days';
  ELSE
    NEW.hold_months := OLD.hold_months;
    NEW.hold_until  := OLD.hold_until;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_hold BEFORE UPDATE ON log_policy FOR EACH ROW EXECUTE FUNCTION hold_retention();

CREATE FUNCTION set_log_retention(p_months int) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_everywhere('admin', 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  UPDATE log_policy SET retention_months = p_months;
END $$;

-- Entries older than this may be deleted
CREATE FUNCTION log_cutoff() RETURNS timestamptz LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT now() - make_interval(months => log_months());
$$;

------------------------------------------------------------------- The log
CREATE TABLE security_event (
  seq       bigint       PRIMARY KEY,                  -- without gaps
  at        timestamptz  NOT NULL,
  category  varchar(10)  NOT NULL CHECK (category IN ('signin','refused','change','admin','read','system')),
  event     varchar(100) NOT NULL,
  result    varchar(6)   NOT NULL CHECK (result IN ('ok','failed','denied')),
  who       varchar(100) NOT NULL,                     -- account or system. Never a name or a personnummer
  ip        varchar(45)  NOT NULL,
  portal    varchar(6)   NOT NULL CHECK (portal IN ('','public','admin')),
  detail    varchar(500) NOT NULL,
  prev_hash char(64)     NOT NULL,                     -- the hash of the entry before
  hash      char(64)     NOT NULL
);
CREATE INDEX ix_security_event_at  ON security_event (at);
CREATE INDEX ix_security_event_who ON security_event (who, at);

CREATE TABLE security_log_state (                      -- exactly one row: both ends of the chain
  id         boolean  PRIMARY KEY DEFAULT true CHECK (id),
  first_seq  bigint   NOT NULL DEFAULT 0,              -- the last entry that was deleted because of its age
  first_hash char(64) NOT NULL DEFAULT repeat('0', 64),
  last_seq   bigint   NOT NULL DEFAULT 0,              -- the newest entry
  last_hash  char(64) NOT NULL DEFAULT repeat('0', 64)
);
INSERT INTO security_log_state DEFAULT VALUES;

CREATE FUNCTION security_event_hash(e security_event) RETURNS text LANGUAGE sql STABLE
SET search_path = public, pg_temp AS $$
  SELECT encode(sha256(convert_to(concat_ws(chr(31), e.prev_hash, e.seq,
           to_char(e.at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
           e.category, e.event, e.result, e.who, e.ip, e.portal, e.detail), 'UTF8')), 'hex');
$$;

-- The only way to add an entry. Call it in a transaction of its own when something was refused, or it is rolled back too.
CREATE FUNCTION log_security_event(p_category text, p_event text, p_result text, p_who text,
  p_ip text DEFAULT '', p_portal text DEFAULT '', p_detail text DEFAULT '') RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE e security_event; s security_log_state;
BEGIN
  SELECT * INTO s FROM security_log_state FOR UPDATE;             -- one at a time, so the numbers have no gaps
  e.seq := s.last_seq + 1;  e.prev_hash := s.last_hash;  e.at := clock_timestamp();
  e.category := p_category; e.result := p_result;        e.portal := COALESCE(p_portal, '');
  e.event  := left(regexp_replace(p_event, '[[:cntrl:]]', ' ', 'g'), 100);     -- one line, no forged separators
  e.who    := left(regexp_replace(COALESCE(NULLIF(p_who, ''), '-'), '[[:cntrl:]]', ' ', 'g'), 100);
  e.ip     := left(regexp_replace(COALESCE(p_ip, ''), '[[:cntrl:]]', ' ', 'g'), 45);
  e.detail := left(regexp_replace(COALESCE(p_detail, ''), '[[:cntrl:]]', ' ', 'g'), 500);
  e.hash := security_event_hash(e);
  INSERT INTO security_event VALUES (e.*);
  UPDATE security_log_state SET last_seq = e.seq, last_hash = e.hash;
  RETURN e.seq;
END $$;

-- The first entry that has been changed or removed. Empty = the log is whole
CREATE FUNCTION verify_security_log() RETURNS bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  WITH c AS (
    SELECT e.seq, e.prev_hash, e.hash, security_event_hash(e) AS want,
           lag(e.seq,  1, s.first_seq)          OVER (ORDER BY e.seq) AS before_seq,
           lag(e.hash, 1, s.first_hash::bpchar) OVER (ORDER BY e.seq) AS before_hash
      FROM security_event e, security_log_state s
  ), bad AS (
    SELECT min(before_seq + 1) AS seq FROM c WHERE seq <> before_seq + 1 OR prev_hash <> before_hash OR hash <> want
  )
  SELECT COALESCE(b.seq, CASE WHEN COALESCE((SELECT max(seq) FROM security_event), s.first_seq) <> s.last_seq   -- gone from the end
                              THEN COALESCE((SELECT max(seq) FROM security_event), s.first_seq) + 1 END)
    FROM bad b, security_log_state s;
$$;

------------------------------------------------- No log can be changed afterwards
-- Also stops the owner of the tables, by mistake or in a hurry. A superuser can still remove the trigger; that is what
-- the copy on the log server is for. The argument is the column with the time of the entry.
CREATE FUNCTION protect_log() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF (to_jsonb(OLD) ->> TG_ARGV[0])::timestamptz < log_cutoff() THEN RETURN OLD; END IF;
    RAISE EXCEPTION 'A log entry cannot be deleted before its time';
  END IF;
  RAISE EXCEPTION 'A log cannot be changed or emptied';
END $$;
DO $$
DECLARE t text; c text;
BEGIN
  FOR t, c IN VALUES ('security_event','at'), ('change_history','changed_at'), ('access_log','event_at'),
                     ('sensitive_read_log','read_at'), ('site_admin_log','at') LOOP
    EXECUTE format('CREATE TRIGGER trg_protect BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION protect_log(%L)', t, c);
    EXECUTE format('CREATE TRIGGER trg_no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION protect_log(%L)', t, c);
  END LOOP;
END $$;

-- Every night: deletes security_event and sensitive_read_log past their time. The other logs are kept (see the .md).
CREATE FUNCTION delete_old_security_log() RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE upto bigint; h char(64); n bigint;
BEGIN
  PERFORM 1 FROM security_log_state FOR UPDATE;
  SELECT COALESCE((SELECT min(seq) - 1 FROM security_event WHERE at >= log_cutoff()),
                  (SELECT max(seq) FROM security_event)) INTO upto;
  SELECT hash INTO h FROM security_event WHERE seq = upto;
  DELETE FROM sensitive_read_log WHERE read_at < log_cutoff();
  IF h IS NULL THEN RETURN 0; END IF;
  DELETE FROM security_event WHERE seq <= upto;
  GET DIAGNOSTICS n = ROW_COUNT;
  UPDATE security_log_state SET first_seq = upto, first_hash = h;
  PERFORM log_security_event('system', 'old log entries deleted', 'ok', 'system',
    p_detail => format('%s entries, up to number %s, older than %s months', n, upto, log_months()));
  RETURN n;
END $$;

-------------------------------- UUID, date, actor and history, as everywhere
ALTER TABLE log_policy
  ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  ADD created_at timestamptz NOT NULL,
  ADD created_by bigint NOT NULL REFERENCES actor(id),
  ADD updated_at timestamptz,
  ADD updated_by bigint REFERENCES actor(id),
  ADD row_version int NOT NULL;
CREATE TRIGGER trg_stamp   BEFORE INSERT OR UPDATE ON log_policy FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_history AFTER  INSERT OR UPDATE ON log_policy FOR EACH ROW EXECUTE FUNCTION log_change();
INSERT INTO log_policy DEFAULT VALUES;

------------------------------------------------------------------ Row rules
ALTER TABLE log_policy         ENABLE ROW LEVEL SECURITY;
ALTER TABLE security_event     ENABLE ROW LEVEL SECURITY;
ALTER TABLE security_log_state ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON log_policy         FOR SELECT TO app_user  USING (true);      -- people are told how long the log is kept
CREATE POLICY p_read ON security_event     FOR SELECT TO app_admin USING (may_everywhere('log', 'read'));
CREATE POLICY p_read ON security_log_state FOR SELECT TO app_admin USING (may_everywhere('log', 'read'));

REVOKE ALL ON log_policy, security_event, security_log_state FROM PUBLIC;
GRANT SELECT ON log_policy TO app_user;
GRANT SELECT ON security_event, security_log_state TO app_admin;
REVOKE ALL ON FUNCTION log_months(), log_cutoff(), set_log_retention(int), verify_security_log(), delete_old_security_log(),
  security_event_hash(security_event), log_security_event(text,text,text,text,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION log_security_event(text,text,text,text,text,text,text) TO app_user, app_sync, app_scan, app_api;
GRANT EXECUTE ON FUNCTION set_log_retention(int), verify_security_log() TO app_admin;
GRANT EXECUTE ON FUNCTION delete_old_security_log(), verify_security_log() TO app_sync;
COMMIT;
