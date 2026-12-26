-- Documentation: backup.md
-- CENTRAL database: when the full backup is made, and how each one went (PostgreSQL 15+)
-- Run after org_agreement.sql, as the owner of the tables. Set app.actor_id first: the settings row is stamped.
--
-- The backup itself is made by a program outside the database: web/sisal_web/backup_db.py. It encrypts what pg_dump gives it
-- and never writes anything unencrypted. Neither the recovery key nor the signing key is ever in the database.
BEGIN;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_backup') THEN CREATE ROLE app_backup NOLOGIN; END IF;
END $$;

CREATE TABLE backup_policy (                          -- exactly one row
  id        boolean     PRIMARY KEY DEFAULT true CHECK (id),
  enabled   boolean     NOT NULL DEFAULT true,
  every     varchar(4)  NOT NULL DEFAULT 'day'   CHECK (every IN ('6h','12h','day','week')),
  at_time   time        NOT NULL DEFAULT '02:00' CHECK (extract(second FROM at_time) = 0),  -- Swedish time
  weekday   smallint    NOT NULL DEFAULT 6       CHECK (weekday BETWEEN 0 AND 6),        -- 0 = Monday. Only for 'week'
  keep_days smallint    NOT NULL DEFAULT 30      CHECK (keep_days BETWEEN 7 AND 365),    -- for new backups; the file has its own date
  since     timestamptz NOT NULL DEFAULT now()                                           -- times before this are not caught up
);

CREATE TABLE backup_run (                             -- one row for each try. Never changed
  id      bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at      timestamptz NOT NULL DEFAULT now(),
  ok      boolean     NOT NULL,
  file_id char(16)    CHECK (file_id ~ '^[0-9a-f]{16}$'),
  key_id  char(16)    CHECK (key_id ~ '^[0-9A-F]{16}$'),      -- which recovery key it needs. Only its name
  size    bigint,
  error   varchar(200),
  CHECK (ok = (error IS NULL)),
  CHECK (NOT ok OR num_nulls(file_id, key_id, size) = 0)
);
CREATE INDEX ix_backup_run_at ON backup_run (at);

------------------------------------------------------------------ Admins of every site
CREATE FUNCTION set_backup_policy(p_enabled boolean, p_every text, p_at time, p_weekday int, p_keep_days int) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_everywhere('admin', 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  UPDATE backup_policy SET enabled = p_enabled, every = p_every, at_time = p_at, weekday = p_weekday, keep_days = p_keep_days, since = now();
END $$;

-- For the pages: is the schedule on, but the latest good backup older than it should be, with three hours to spare?
CREATE FUNCTION backup_late() RETURNS boolean LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_everywhere('admin', 'read') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  RETURN (SELECT p.enabled AND now() - COALESCE((SELECT max(at) FROM backup_run WHERE ok), p.since)
                 > interval '3 hours' + CASE p.every WHEN '6h' THEN interval '6 hours' WHEN '12h' THEN interval '12 hours'
                                                     WHEN 'day' THEN interval '24 hours' ELSE interval '168 hours' END
            FROM backup_policy p);
END $$;

------------------------------------------------------------------ The backup program
CREATE FUNCTION log_backup(p_file_id text, p_key_id text, p_size bigint, p_error text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  INSERT INTO backup_run (ok, file_id, key_id, size, error) VALUES (p_error IS NULL, p_file_id, p_key_id, p_size, left(p_error, 200));
  PERFORM log_security_event('system', CASE WHEN p_error IS NULL THEN 'backup made' ELSE 'backup failed' END,
                             CASE WHEN p_error IS NULL THEN 'ok' ELSE 'failed' END, 'system', '', '',
                             concat_ws(', ', 'full', p_file_id, p_size || ' bytes', 'key ' || p_key_id, p_error));
END $$;

------------------------------------------------------------------ Common columns, history and rights
ALTER TABLE backup_policy
  ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  ADD created_at timestamptz NOT NULL,
  ADD created_by bigint NOT NULL REFERENCES actor(id),
  ADD updated_at timestamptz,
  ADD updated_by bigint REFERENCES actor(id),
  ADD row_version int NOT NULL;
CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE ON backup_policy FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_history AFTER INSERT OR UPDATE ON backup_policy FOR EACH ROW EXECUTE FUNCTION log_change();
INSERT INTO backup_policy DEFAULT VALUES;

ALTER TABLE backup_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE backup_run    ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON backup_policy FOR SELECT TO app_admin USING (may_everywhere('admin', 'read'));
CREATE POLICY p_read ON backup_run    FOR SELECT TO app_admin USING (may_everywhere('admin', 'read'));
-- So that a login without BYPASSRLS gets as far as to pg_dump, which then stops, and the failure is logged
CREATE POLICY p_job  ON backup_policy FOR SELECT TO app_backup USING (true);
CREATE POLICY p_job  ON backup_run    FOR SELECT TO app_backup USING (true);
REVOKE ALL ON backup_policy, backup_run FROM PUBLIC;
GRANT SELECT ON backup_policy, backup_run TO app_admin;

REVOKE ALL ON FUNCTION set_backup_policy(boolean,text,time,int,int), backup_late(), log_backup(text,text,bigint,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION set_backup_policy(boolean,text,time,int,int), backup_late() TO app_admin;
GRANT EXECUTE ON FUNCTION log_backup(text,text,bigint,text) TO app_backup;

-- pg_dump must read every table. The login also needs BYPASSRLS, which a role cannot pass on: see backup.md
GRANT pg_read_all_data TO app_backup;
COMMIT;
