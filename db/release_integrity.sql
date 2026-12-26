-- Documentation: release_integrity.md
-- CENTRAL database: signed releases, and the result of every check of pages and code (PostgreSQL 15+)
-- Run after sites.sql, as the owner of the tables.
--
-- The application compares its files with the newest release (web/sisal_web/integrity.py). It can read the releases here but
-- never add or change one, and it checks the signature itself: PostgreSQL has no function for Ed25519.
BEGIN;

CREATE TABLE app_release (
  id         int          GENERATED ALWAYS AS IDENTITY PRIMARY KEY,   -- the highest is the one that should be running
  version    varchar(40)  NOT NULL UNIQUE,
  made_at    timestamptz  NOT NULL,
  body       bytea        NOT NULL,                    -- release.json byte for byte, since that is what is signed
  signature  bytea        NOT NULL CHECK (octet_length(signature) = 64),
  added_at   timestamptz  NOT NULL DEFAULT now()
);

CREATE TABLE release_check (
  id         bigint       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at         timestamptz  NOT NULL DEFAULT clock_timestamp(),
  status     varchar(13)  NOT NULL CHECK (status IN ('ok','changed','old','no_release','bad_signature')),
  version    varchar(40),                              -- the release that the files were compared with
  files      int          NOT NULL CHECK (files >= 0),
  problem    varchar(300) NOT NULL DEFAULT '',
  names      jsonb        NOT NULL DEFAULT '{}'        -- {"changed": [...], "missing": [...], "added": [...]}, at most 20 of each
);
CREATE INDEX ix_release_check_at ON release_check (at);

-- Register a release when it is installed. For the owner of the tables only: no application role may call it.
CREATE FUNCTION add_release(p_body bytea, p_signature bytea) RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE b jsonb := convert_from(p_body, 'UTF8')::jsonb; n int;
BEGIN
  IF b ->> 'kind' IS DISTINCT FROM 'sisal-release' OR jsonb_typeof(b -> 'files') IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'This is not a SISAL release';
  END IF;
  IF (b ->> 'created')::timestamptz <= (SELECT max(made_at) FROM app_release) THEN
    RAISE EXCEPTION 'A newer release is already registered. To go back, build and sign the old code as a new version';
  END IF;
  INSERT INTO app_release (version, made_at, body, signature)
  VALUES (b ->> 'version', (b ->> 'created')::timestamptz, p_body, p_signature) RETURNING id INTO n;
  PERFORM log_security_event('system', 'release registered', 'ok', 'setup', p_detail => 'version ' || (b ->> 'version'));
  RETURN n;
END $$;

-- Save the result of a check. Anything but ok also goes to the security log, and so to the log server.
CREATE FUNCTION save_release_check(p_status text, p_version text, p_files int, p_problem text DEFAULT '', p_names jsonb DEFAULT '{}')
RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  INSERT INTO release_check (status, version, files, problem, names)
  VALUES (p_status, p_version, p_files, left(COALESCE(p_problem, ''), 300), COALESCE(p_names, '{}'));
  IF p_status <> 'ok' THEN
    PERFORM log_security_event('system', 'pages or code do not match the release', 'failed', 'system',
                               p_detail => concat_ws(': ', p_status, NULLIF(p_problem, '')));
  END IF;
END $$;

-- Every night: checks are kept as long as the security log
CREATE FUNCTION delete_old_release_checks() RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n bigint;
BEGIN
  DELETE FROM release_check WHERE at < log_cutoff();
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

------------------------------------------------- Neither can be changed afterwards
CREATE FUNCTION protect_release() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'A release cannot be changed or removed';
END $$;
CREATE TRIGGER trg_protect     BEFORE UPDATE OR DELETE ON app_release FOR EACH ROW       EXECUTE FUNCTION protect_release();
CREATE TRIGGER trg_no_truncate BEFORE TRUNCATE         ON app_release FOR EACH STATEMENT EXECUTE FUNCTION protect_release();
CREATE TRIGGER trg_protect     BEFORE UPDATE OR DELETE ON release_check FOR EACH ROW       EXECUTE FUNCTION protect_log('at');
CREATE TRIGGER trg_no_truncate BEFORE TRUNCATE         ON release_check FOR EACH STATEMENT EXECUTE FUNCTION protect_log('at');

------------------------------------------------------------------ Row rules
ALTER TABLE app_release   ENABLE ROW LEVEL SECURITY;
ALTER TABLE release_check ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON app_release   FOR SELECT TO app_admin, app_sync USING (true);      -- checksums are not secret
CREATE POLICY p_read ON release_check FOR SELECT TO app_admin USING (may_everywhere('log', 'read'));

REVOKE ALL ON app_release, release_check FROM PUBLIC;
GRANT SELECT ON app_release TO app_admin, app_sync;
GRANT SELECT ON release_check TO app_admin;
REVOKE ALL ON FUNCTION add_release(bytea, bytea), save_release_check(text, text, int, text, jsonb), delete_old_release_checks() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION save_release_check(text, text, int, text, jsonb) TO app_admin, app_sync;
GRANT EXECUTE ON FUNCTION delete_old_release_checks() TO app_sync;
COMMIT;
