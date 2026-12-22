-- Documentation: admin_accounts.md
-- CENTRAL database: administrative accounts and rights, separate from ordinary users (PostgreSQL 15+)
-- Run after sync_roles_and_priorities.sql, as the owner of the tables.
-- Replaces data_grant. Ordinary people have no administrative rights at all after this.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM data_grant) THEN
    RAISE EXCEPTION 'data_grant is not empty: note its contents, empty it and give the rights again to admin accounts'; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_admin') THEN CREATE ROLE app_admin NOLOGIN; END IF;
END $$;
GRANT app_user TO app_admin;       -- the admin portal logs in with a member of app_admin
INSERT INTO data_class VALUES ('admin','Administrative accounts');

------------------------------------------------------------------- Accounts
CREATE TABLE admin_account (
  id          bigint PRIMARY KEY,
  code        varchar(50) NOT NULL UNIQUE,         -- e.g. 'adm-anna'
  kind        varchar(9)  NOT NULL CHECK (kind IN ('personal','service','emergency')),
  owner_id    bigint      NOT NULL REFERENCES person(id),   -- always a responsible person
  status      varchar(8)  NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','active','paused','closed')),
  valid_to    timestamptz NOT NULL,                -- must be renewed
  approved_by bigint      REFERENCES person(id)
);
CREATE UNIQUE INDEX ux_admin_personal ON admin_account (owner_id) WHERE kind = 'personal' AND status <> 'closed';
ALTER TABLE actor ADD admin_account_id bigint UNIQUE REFERENCES admin_account(id);

-- The login of the account. It may never be the same as someone's ordinary login.
CREATE TABLE admin_identity (
  id           bigint PRIMARY KEY,
  account_id   bigint   NOT NULL REFERENCES admin_account(id),
  provider_id  smallint NOT NULL REFERENCES identity_provider(id),
  subject_bidx bytea    NOT NULL,
  key_id       smallint NOT NULL,
  revoked_at   timestamptz
);
CREATE UNIQUE INDEX ux_admin_identity ON admin_identity (provider_id, subject_bidx) WHERE revoked_at IS NULL;

CREATE FUNCTION keep_logins_apart() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NEW.revoked_at IS NOT NULL THEN RETURN NEW; END IF;
  PERFORM pg_advisory_xact_lock(4713);
  IF (TG_TABLE_NAME = 'admin_identity' AND EXISTS (SELECT 1 FROM person_identity
        WHERE provider_id = NEW.provider_id AND subject_bidx = NEW.subject_bidx AND revoked_at IS NULL))
  OR (TG_TABLE_NAME = 'person_identity' AND EXISTS (SELECT 1 FROM admin_identity
        WHERE provider_id = NEW.provider_id AND subject_bidx = NEW.subject_bidx AND revoked_at IS NULL)) THEN
    RAISE EXCEPTION 'The same login cannot be used for both a user and an admin account'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_apart BEFORE INSERT OR UPDATE ON admin_identity  FOR EACH ROW EXECUTE FUNCTION keep_logins_apart();
CREATE TRIGGER trg_apart BEFORE INSERT OR UPDATE ON person_identity FOR EACH ROW EXECUTE FUNCTION keep_logins_apart();

------------------------------------------------------------------- Sessions
CREATE TABLE admin_session (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  account_id  bigint       NOT NULL REFERENCES admin_account(id),
  token_hash  bytea        NOT NULL UNIQUE,
  method      varchar(11)  NOT NULL CHECK (method IN ('passkey','smartcard','certificate')),
  reason      varchar(200),
  opened_at   timestamptz  NOT NULL DEFAULT now(),
  expires_at  timestamptz  NOT NULL,
  ended_at    timestamptz,
  reviewed_by bigint       REFERENCES person(id),
  reviewed_at timestamptz
);

-- Call only after the login itself has been verified by the admin portal
CREATE FUNCTION open_admin_session(p_account bigint, p_method text, p_factors smallint[], p_reason text DEFAULT NULL)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a admin_account; tok uuid := gen_random_uuid(); n int;
BEGIN
  SELECT * INTO a FROM admin_account WHERE id = p_account;
  SELECT count(DISTINCT f) INTO n FROM unnest(p_factors) f WHERE f IN (1,2,3);
  IF a.id IS NULL OR a.status <> 'active' OR now() >= a.valid_to
     OR EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = a.owner_id AND b.lifted_at IS NULL) THEN
    RAISE EXCEPTION 'The account cannot be used'; END IF;
  IF (a.kind = 'service') <> (p_method = 'certificate') THEN RAISE EXCEPTION 'Wrong login method for this account'; END IF;
  IF a.kind <> 'service' AND n < 2 THEN RAISE EXCEPTION 'MFA is required'; END IF;
  IF a.kind = 'emergency' AND length(trim(COALESCE(p_reason, ''))) < 10 THEN
    RAISE EXCEPTION 'Emergency accounts require a reason'; END IF;
  INSERT INTO admin_session (account_id, token_hash, method, reason, expires_at)
  VALUES (p_account, sha256(convert_to(tok::text, 'UTF8')), p_method, p_reason,
          now() + CASE a.kind WHEN 'emergency' THEN interval '1 hour' ELSE interval '4 hours' END);
  RETURN tok;
END $$;

-- The admin account in use, or empty. Four things must hold: the admin portal's database
-- login, an admin actor, an open session for that account, and an owner who is not blocked.
CREATE FUNCTION my_account() RETURNS bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT a.id FROM actor ac
    JOIN admin_account a ON a.id = ac.admin_account_id AND a.status = 'active' AND now() < a.valid_to
    JOIN admin_session s ON s.account_id = a.id AND s.ended_at IS NULL AND now() < s.expires_at
     AND s.token_hash = sha256(convert_to(current_setting('app.admin_session', true), 'UTF8'))
   WHERE ac.id = NULLIF(current_setting('app.actor_id', true), '')::bigint
     AND pg_has_role(session_user, 'app_admin', 'MEMBER')
     AND NOT EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = a.owner_id AND b.lifted_at IS NULL);
$$;
CREATE FUNCTION end_admin_session() RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE admin_session SET ended_at = now() WHERE account_id = my_account() AND ended_at IS NULL
     AND token_hash = sha256(convert_to(current_setting('app.admin_session', true), 'UTF8'));
$$;

--------------------------------------------------------------------- Rights
CREATE TABLE admin_right (
  id          bigint PRIMARY KEY,
  account_id  bigint      NOT NULL REFERENCES admin_account(id),
  role_id     smallint    NOT NULL REFERENCES data_role(id),
  location_id bigint      NOT NULL REFERENCES location(id),   -- covers everything below it
  valid_from  timestamptz NOT NULL,
  valid_to    timestamptz NOT NULL,
  approved_by bigint      REFERENCES person(id),
  approved_at timestamptz,
  revoked_at  timestamptz,
  CHECK (valid_to > valid_from)
);
CREATE INDEX ix_admin_right ON admin_right (account_id) WHERE revoked_at IS NULL;

DROP FUNCTION may_delegate(bigint, smallint, bigint);
DROP FUNCTION active_grants(bigint);
DROP TABLE data_grant;
DROP FUNCTION check_data_grant();

CREATE FUNCTION active_rights(p_account bigint) RETURNS SETOF admin_right
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT g.* FROM admin_right g JOIN data_role r ON r.id = g.role_id
   WHERE g.account_id = p_account AND g.revoked_at IS NULL
     AND now() >= g.valid_from AND now() < g.valid_to
     AND (NOT r.two_person OR g.approved_by IS NOT NULL);
$$;
CREATE OR REPLACE FUNCTION my_scopes(p_class text, p_action text) RETURNS SETOF bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT DISTINCT g.location_id FROM active_rights(my_account()) g
   WHERE EXISTS (SELECT 1 FROM data_role_permission p
                  WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                    AND p.class_code = p_class AND p.action = p_action);
$$;
CREATE FUNCTION may_delegate(p_account bigint, p_role smallint, p_location bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM active_rights(p_account) g
      JOIN data_role r     ON r.id = g.role_id AND r.can_delegate
      JOIN location_tree t ON t.ancestor_id = g.location_id AND t.descendant_id = p_location
     WHERE p_role <> g.role_id AND p_role IN (SELECT effective_data_roles(g.role_id)));
$$;
CREATE OR REPLACE FUNCTION may_give(p_role smallint, p_location bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT may_delegate(my_account(), p_role, p_location);
$$;

CREATE FUNCTION check_admin_right() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r data_role; a admin_account; giver bigint; u bigint := me();   -- empty for the owner's setup
BEGIN
  SELECT * INTO r FROM data_role WHERE id = NEW.role_id;
  SELECT * INTO a FROM admin_account WHERE id = NEW.account_id;
  IF TG_OP = 'INSERT' THEN
    IF NEW.valid_to > NEW.valid_from + make_interval(days => r.max_days) THEN
      RAISE EXCEPTION 'This role can be given for at most % days', r.max_days; END IF;
    IF a.status = 'closed' THEN RAISE EXCEPTION 'The account is closed'; END IF;
    IF a.kind = 'service' AND EXISTS (SELECT 1 FROM data_role x WHERE x.can_delegate
         AND x.id IN (SELECT effective_data_roles(NEW.role_id))) THEN
      RAISE EXCEPTION 'A service account cannot give rights to others'; END IF;
    IF u IS NOT NULL THEN
      IF a.owner_id = u THEN RAISE EXCEPTION 'Nobody can give rights to their own account'; END IF;
      IF NOT may_give(NEW.role_id, NEW.location_id) THEN
        RAISE EXCEPTION 'You can only give roles below your own, within your own place'; END IF;
      IF NEW.approved_by IS NOT NULL THEN RAISE EXCEPTION 'Someone else must confirm the right afterwards'; END IF;
    END IF;
    RETURN NEW;
  END IF;
  IF (NEW.account_id, NEW.role_id, NEW.location_id, NEW.valid_from) IS DISTINCT FROM
     (OLD.account_id, OLD.role_id, OLD.location_id, OLD.valid_from) OR NEW.valid_to > OLD.valid_to
     OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NULL) THEN
    RAISE EXCEPTION 'A right can only be confirmed, shortened or revoked'; END IF;
  IF NEW.approved_by IS DISTINCT FROM OLD.approved_by AND u IS NOT NULL THEN
    SELECT person_id INTO giver FROM actor WHERE id = OLD.created_by;
    IF OLD.approved_by IS NOT NULL OR NEW.approved_by IS DISTINCT FROM u THEN
      RAISE EXCEPTION 'You can only confirm as yourself, and only once'; END IF;
    IF u = a.owner_id OR u = giver THEN
      RAISE EXCEPTION 'The person who gives or receives the right cannot confirm it'; END IF;
    IF NOT may_give(NEW.role_id, NEW.location_id) THEN RAISE EXCEPTION 'You are not allowed to confirm this right'; END IF;
    NEW.approved_at := now();
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON admin_right FOR EACH ROW EXECUTE FUNCTION check_admin_right();

-------------------------------- UUID, date, actor and history, as everywhere
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['admin_account','admin_identity','admin_right'] LOOP
    EXECUTE format('ALTER TABLE %I
      ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
      ADD created_at timestamptz NOT NULL,
      ADD created_by bigint NOT NULL REFERENCES actor(id),
      ADD updated_at timestamptz,
      ADD updated_by bigint REFERENCES actor(id),
      ADD row_version int NOT NULL', t);
    EXECUTE format('CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE
      ON %I FOR EACH ROW EXECUTE FUNCTION stamp_row()', t);
    EXECUTE format('CREATE TRIGGER trg_history AFTER INSERT OR UPDATE
      ON %I FOR EACH ROW EXECUTE FUNCTION log_change()', t);
  END LOOP;
END $$;

--------------------------------------------------------- Managing accounts
CREATE FUNCTION add_admin_account(p_id bigint, p_actor_id bigint, p_code text, p_kind text, p_owner bigint, p_valid_to timestamptz)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_everywhere('admin','create') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF p_owner = me() THEN RAISE EXCEPTION 'Nobody can create an admin account for themselves'; END IF;
  IF p_valid_to > now() + interval '365 days' THEN RAISE EXCEPTION 'An account lasts at most one year'; END IF;
  INSERT INTO admin_account (id, code, kind, owner_id, valid_to) VALUES (p_id, p_code, p_kind, p_owner, p_valid_to);
  INSERT INTO actor (id, kind, person_id, name, admin_account_id) VALUES (p_actor_id, 4, p_owner, p_code, p_id);
END $$;

CREATE FUNCTION set_admin_account(p_id bigint, p_status text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a admin_account; maker bigint;
BEGIN
  IF NOT may_everywhere('admin','update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  SELECT * INTO a FROM admin_account WHERE id = p_id FOR UPDATE;
  IF a.id IS NULL OR a.status = 'closed' OR p_status NOT IN ('active','paused','closed') THEN
    RAISE EXCEPTION 'That change is not possible'; END IF;
  IF p_status = 'active' THEN
    SELECT person_id INTO maker FROM actor WHERE id = a.created_by;
    IF me() = a.owner_id OR (a.status = 'pending' AND me() IS NOT DISTINCT FROM maker) THEN
      RAISE EXCEPTION 'A second person must approve the account'; END IF;
  ELSE
    UPDATE admin_session SET ended_at = now() WHERE account_id = p_id AND ended_at IS NULL;
  END IF;
  UPDATE admin_account SET status = p_status,
         approved_by = CASE WHEN p_status = 'active' THEN me() ELSE approved_by END WHERE id = p_id;
END $$;

-- Every use of an emergency account must be reviewed by someone else
CREATE FUNCTION review_emergency(p_session bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_everywhere('log','read') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  UPDATE admin_session s SET reviewed_by = me(), reviewed_at = now() FROM admin_account a
   WHERE s.id = p_session AND a.id = s.account_id AND a.kind = 'emergency' AND a.owner_id <> me() AND s.reviewed_at IS NULL;
  IF NOT FOUND THEN RAISE EXCEPTION 'Nothing to review, or it is your own use'; END IF;
END $$;

CREATE VIEW admin_overview WITH (security_invoker = true) AS
SELECT a.code, a.kind, a.owner_id, a.status, a.valid_to AS account_ends, r.name AS role, l.name AS place, g.valid_to AS right_ends
  FROM admin_account a LEFT JOIN admin_right g ON g.account_id = a.id AND g.revoked_at IS NULL AND now() < g.valid_to
  LEFT JOIN data_role r ON r.id = g.role_id LEFT JOIN location l ON l.id = g.location_id;

------------------------------------------------------------------ Row rules
ALTER TABLE admin_account  ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin_right    ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin_session  ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON admin_account FOR SELECT TO app_admin USING (id = my_account() OR may_everywhere('admin','read'));
CREATE POLICY p_read ON admin_right   FOR SELECT TO app_admin
  USING (account_id = my_account() OR may_give(role_id, location_id) OR may_everywhere('admin','read'));
CREATE POLICY p_add  ON admin_right   FOR INSERT TO app_admin WITH CHECK (may_give(role_id, location_id));
CREATE POLICY p_edit ON admin_right   FOR UPDATE TO app_admin USING (may_give(role_id, location_id));
CREATE POLICY p_read ON admin_session FOR SELECT TO app_admin USING (account_id = my_account() OR may_everywhere('log','read'));
REVOKE ALL ON admin_account, admin_identity, admin_right, admin_session FROM PUBLIC;
GRANT SELECT ON admin_account, admin_overview TO app_admin;
GRANT SELECT, INSERT, UPDATE ON admin_right TO app_admin;
GRANT SELECT (id, account_id, method, reason, opened_at, expires_at, ended_at, reviewed_by, reviewed_at) ON admin_session TO app_admin;

REVOKE ALL ON FUNCTION open_admin_session(bigint,text,smallint[],text), end_admin_session(), active_rights(bigint),
  may_delegate(bigint,smallint,bigint), add_admin_account(bigint,bigint,text,text,bigint,timestamptz),
  set_admin_account(bigint,text), review_emergency(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION open_admin_session(bigint,text,smallint[],text), end_admin_session(),
  add_admin_account(bigint,bigint,text,text,bigint,timestamptz), set_admin_account(bigint,text), review_emergency(bigint) TO app_admin;
-- Administrative functions leave the ordinary application
REVOKE EXECUTE ON FUNCTION read_personnummer(bigint,text), add_site(bigint,bigint,bytea,int), set_site(bigint,text,int,text),
  request_primary(text,text), approve_primary(int) FROM app_user;
GRANT EXECUTE ON FUNCTION read_personnummer(bigint,text), add_site(bigint,bigint,bytea,int), set_site(bigint,text,int,text),
  request_primary(text,text), approve_primary(int) TO app_admin;
COMMIT;
