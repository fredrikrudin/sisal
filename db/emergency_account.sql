-- Documentation: emergency_account.md
-- CENTRAL database: the emergency admin account ("break the glass") and its pairs of security keys (PostgreSQL 15+)
-- Run after release_integrity.sql, as the owner of the tables. Set app.actor_id first: the settings row is stamped.
--
-- Both keys of a pair are needed to sign in. The private half of a key never leaves the key, so only public keys are here.
BEGIN;

CREATE TABLE emergency_policy (                       -- exactly one row
  id          boolean     PRIMARY KEY DEFAULT true CHECK (id),
  role_id     smallint    REFERENCES data_role(id),   -- what the account may do. Set once by the owner of the tables, see the .md
  later_by    bigint      REFERENCES person(id),      -- who chose "not now" at the first set-up
  later_at    timestamptz
);
CREATE UNIQUE INDEX ux_admin_emergency ON admin_account (kind) WHERE kind = 'emergency' AND status <> 'closed';   -- one at a time

CREATE TABLE emergency_pair (
  id           bigint      PRIMARY KEY,
  account_id   bigint      NOT NULL REFERENCES admin_account(id),
  made_by      bigint      NOT NULL REFERENCES person(id),
  confirmed_by bigint      REFERENCES person(id),
  confirmed_at timestamptz,
  removed_at   timestamptz,
  CHECK (confirmed_by <> made_by),
  CHECK ((confirmed_by IS NULL) = (confirmed_at IS NULL))
);
CREATE TABLE emergency_key (
  id            bigint       PRIMARY KEY,
  pair_id       bigint       NOT NULL REFERENCES emergency_pair(id),
  side          char(1)      NOT NULL CHECK (side IN ('A','B')),
  credential_id bytea        NOT NULL UNIQUE,          -- a removed key is never taken again
  public_key    bytea        NOT NULL,                 -- COSE
  sign_count    bigint       NOT NULL DEFAULT 0,       -- a count that does not go up may mean a copied key
  place         varchar(80)  NOT NULL CHECK (length(trim(place)) >= 3),    -- where the key is kept. Never a PIN
  last_used_at  timestamptz,                           -- signed in or tested
  UNIQUE (pair_id, side)
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['emergency_policy','emergency_pair','emergency_key'] LOOP
    EXECUTE format('ALTER TABLE %I
      ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
      ADD created_at timestamptz NOT NULL,
      ADD created_by bigint NOT NULL REFERENCES actor(id),
      ADD updated_at timestamptz,
      ADD updated_by bigint REFERENCES actor(id),
      ADD row_version int NOT NULL', t);
    EXECUTE format('CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION stamp_row()', t);
    EXECUTE format('CREATE TRIGGER trg_history AFTER INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION log_change()', t);
  END LOOP;
END $$;
INSERT INTO emergency_policy DEFAULT VALUES;

------------------------------------------------------------------ Who
-- Raises unless the caller is a personal admin of every site. The emergency account never handles itself, or one use of it
-- could leave a way back in.
CREATE FUNCTION need_emergency_admin(p_action text) RETURNS void LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_everywhere('admin', p_action) OR NOT EXISTS (SELECT 1 FROM admin_account WHERE id = my_account() AND kind = 'personal') THEN
    RAISE EXCEPTION 'Not allowed'; END IF;
END $$;

-- Is the caller the emergency account, with no personal admin of every site left whose right still counts?
CREATE FUNCTION emergency_alone() RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM admin_account WHERE id = my_account() AND kind = 'emergency')
     AND NOT EXISTS (
       SELECT 1 FROM admin_account a CROSS JOIN LATERAL active_rights(a.id) g JOIN location l ON l.id = g.location_id AND l.parent_id IS NULL
        WHERE a.kind = 'personal' AND a.status = 'active' AND now() < a.valid_to
          AND EXISTS (SELECT 1 FROM data_role_permission p WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                       AND p.class_code = 'admin' AND p.action = 'update')
          AND NOT EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = a.owner_id AND b.lifted_at IS NULL));
$$;

------------------------------------------------------------------ Setting it up
CREATE FUNCTION emergency_later() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM need_emergency_admin('update');
  UPDATE emergency_policy SET later_by = me(), later_at = now();
END $$;

-- The account itself, pending. It gets no end date that matters: one that had ended by itself would be found out too late.
CREATE FUNCTION add_emergency_account(p_id bigint, p_actor_id bigint, p_code text, p_owner bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM need_emergency_admin('create');
  IF p_owner = me() THEN RAISE EXCEPTION 'Somebody else must be responsible for the account'; END IF;
  IF (SELECT role_id FROM emergency_policy) IS NULL THEN RAISE EXCEPTION 'The owner of the tables must choose the role first'; END IF;
  INSERT INTO admin_account (id, code, kind, owner_id, valid_to) VALUES (p_id, p_code, 'emergency', p_owner, now() + interval '100 years');
  INSERT INTO actor (id, kind, person_id, name, admin_account_id) VALUES (p_actor_id, 4, p_owner, p_code, p_id);
END $$;

CREATE FUNCTION add_emergency_pair(p_id bigint, p_account bigint, p_key_a bigint, p_cred_a bytea, p_public_a bytea, p_count_a bigint, p_place_a text,
  p_key_b bigint, p_cred_b bytea, p_public_b bytea, p_count_b bigint, p_place_b text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a admin_account;
BEGIN
  PERFORM need_emergency_admin('create');
  SELECT * INTO a FROM admin_account WHERE id = p_account AND kind = 'emergency' AND status IN ('pending','active') FOR UPDATE;
  IF a.id IS NULL THEN RAISE EXCEPTION 'No such emergency account'; END IF;
  IF a.owner_id = me() THEN RAISE EXCEPTION 'The responsible person cannot register keys'; END IF;
  IF (SELECT count(*) FROM emergency_pair WHERE account_id = p_account AND removed_at IS NULL) >= 4 THEN RAISE EXCEPTION 'At most four pairs'; END IF;
  IF lower(regexp_replace(trim(p_place_a), '\s+', ' ', 'g')) = lower(regexp_replace(trim(p_place_b), '\s+', ' ', 'g')) THEN
    RAISE EXCEPTION 'Keep the two keys in different places'; END IF;
  INSERT INTO emergency_pair (id, account_id, made_by) VALUES (p_id, p_account, me());
  INSERT INTO emergency_key (id, pair_id, side, credential_id, public_key, sign_count, place) VALUES
    (p_key_a, p_id, 'A', p_cred_a, p_public_a, p_count_a, p_place_a), (p_key_b, p_id, 'B', p_cred_b, p_public_b, p_count_b, p_place_b);
END $$;

-- The second admin. The first confirmed pair also opens the account and gives it its right.
CREATE FUNCTION confirm_emergency_pair(p_id bigint, p_right_id bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE p emergency_pair; a admin_account;
BEGIN
  PERFORM need_emergency_admin('update');
  SELECT * INTO p FROM emergency_pair WHERE id = p_id AND confirmed_by IS NULL AND removed_at IS NULL AND created_at > now() - interval '7 days' FOR UPDATE;
  IF p.id IS NULL THEN RAISE EXCEPTION 'Nothing to confirm'; END IF;
  SELECT * INTO a FROM admin_account WHERE id = p.account_id FOR UPDATE;
  IF a.status NOT IN ('pending','active') THEN RAISE EXCEPTION 'The account cannot be used'; END IF;
  IF me() IN (p.made_by, a.owner_id) THEN RAISE EXCEPTION 'Neither the one who registered the keys nor the responsible person can confirm them'; END IF;
  UPDATE emergency_pair SET confirmed_by = me(), confirmed_at = now() WHERE id = p_id;
  IF a.status = 'pending' THEN
    UPDATE admin_account SET status = 'active', approved_by = me() WHERE id = a.id;
    INSERT INTO admin_right (id, account_id, role_id, location_id, valid_from, valid_to, approved_by, approved_at)
    SELECT p_right_id, a.id, e.role_id, l.id, now(), a.valid_to, me(), now() FROM emergency_policy e, location l WHERE l.parent_id IS NULL;
  END IF;
END $$;

-- Counts at once. The last pair in use cannot go; close the account instead with set_admin_account(id, 'closed').
CREATE FUNCTION remove_emergency_pair(p_id bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE p emergency_pair;
BEGIN
  PERFORM need_emergency_admin('update');
  SELECT * INTO p FROM emergency_pair WHERE id = p_id;
  PERFORM 1 FROM admin_account WHERE id = p.account_id FOR UPDATE;       -- one at a time, so two admins cannot take one each
  SELECT * INTO p FROM emergency_pair WHERE id = p_id AND removed_at IS NULL;
  IF p.id IS NULL THEN RAISE EXCEPTION 'No such pair'; END IF;
  IF p.confirmed_by IS NOT NULL THEN
    IF NOT EXISTS (SELECT 1 FROM emergency_pair WHERE account_id = p.account_id AND id <> p_id AND confirmed_by IS NOT NULL AND removed_at IS NULL) THEN
      RAISE EXCEPTION 'It is the only pair in use'; END IF;
    UPDATE admin_session SET ended_at = now() WHERE account_id = p.account_id AND ended_at IS NULL;
  END IF;
  UPDATE emergency_pair SET removed_at = now() WHERE id = p_id;
END $$;

------------------------------------------------------------------ Signing in
-- Call only after the admin portal has verified both signatures. Checks that the keys are the two of one confirmed pair.
CREATE FUNCTION open_emergency_session(p_account bigint, p_cred_1 bytea, p_cred_2 bytea, p_reason text) RETURNS uuid LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a admin_account; tok uuid := gen_random_uuid(); n int;
BEGIN
  SELECT * INTO a FROM admin_account WHERE id = p_account AND kind = 'emergency';
  IF a.id IS NULL OR a.status <> 'active' OR now() >= a.valid_to
     OR EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = a.owner_id AND b.lifted_at IS NULL) THEN
    RAISE EXCEPTION 'The account cannot be used'; END IF;
  IF length(trim(COALESCE(p_reason, ''))) < 10 THEN RAISE EXCEPTION 'Emergency accounts require a reason'; END IF;
  SELECT count(*) INTO n FROM emergency_pair p JOIN emergency_key x ON x.pair_id = p.id AND x.side = 'A' JOIN emergency_key y ON y.pair_id = p.id AND y.side = 'B'
   WHERE p.account_id = a.id AND p.confirmed_by IS NOT NULL AND p.removed_at IS NULL
     AND ((x.credential_id, y.credential_id) = (p_cred_1, p_cred_2) OR (x.credential_id, y.credential_id) = (p_cred_2, p_cred_1));
  IF n <> 1 THEN RAISE EXCEPTION 'Both keys of the same pair are needed'; END IF;
  INSERT INTO admin_session (account_id, token_hash, method, reason, expires_at)
  VALUES (a.id, sha256(convert_to(tok::text, 'UTF8')), 'passkey', p_reason, now() + interval '1 hour');
  RETURN tok;
END $$;

-- After each use or test of a key. A count that does not go up is refused, as a possible copy. A key without a counter sends 0.
CREATE FUNCTION emergency_key_used(p_cred bytea, p_count bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  UPDATE emergency_key k SET sign_count = p_count, last_used_at = now() FROM emergency_pair p
   WHERE k.credential_id = p_cred AND p.id = k.pair_id AND p.confirmed_by IS NOT NULL AND p.removed_at IS NULL
     AND (p_count > k.sign_count OR (p_count = 0 AND k.sign_count = 0));
  IF NOT FOUND THEN RAISE EXCEPTION 'Unknown key, or its count did not go up'; END IF;
END $$;

------------------------------------------------------------------ Changes to earlier functions
-- As in admin_accounts.sql, but the emergency account has a function of its own
CREATE OR REPLACE FUNCTION open_admin_session(p_account bigint, p_method text, p_factors smallint[], p_reason text DEFAULT NULL)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a admin_account; tok uuid := gen_random_uuid(); n int;
BEGIN
  SELECT * INTO a FROM admin_account WHERE id = p_account;
  SELECT count(DISTINCT f) INTO n FROM unnest(p_factors) f WHERE f IN (1,2,3);
  IF a.id IS NULL OR a.status <> 'active' OR now() >= a.valid_to
     OR EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = a.owner_id AND b.lifted_at IS NULL) THEN
    RAISE EXCEPTION 'The account cannot be used'; END IF;
  IF a.kind = 'emergency' THEN RAISE EXCEPTION 'Use open_emergency_session()'; END IF;
  IF (a.kind = 'service') <> (p_method = 'certificate') THEN RAISE EXCEPTION 'Wrong login method for this account'; END IF;
  IF a.kind <> 'service' AND n < 2 THEN RAISE EXCEPTION 'MFA is required'; END IF;
  INSERT INTO admin_session (account_id, token_hash, method, reason, expires_at)
  VALUES (p_account, sha256(convert_to(tok::text, 'UTF8')), p_method, p_reason, now() + interval '4 hours');
  RETURN tok;
END $$;

-- As in sites.sql, but never for the emergency account
CREATE OR REPLACE FUNCTION add_admin_account(p_id bigint, p_actor_id bigint, p_code text, p_kind text, p_owner bigint, p_valid_to timestamptz)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT (may_everywhere('admin','create') OR (p_kind = 'personal' AND may_person('admin','create',p_owner))) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF p_kind = 'emergency' THEN RAISE EXCEPTION 'Use add_emergency_account()'; END IF;
  IF p_owner = me() THEN RAISE EXCEPTION 'Nobody can create an admin account for themselves'; END IF;
  IF p_valid_to > now() + interval '365 days' THEN RAISE EXCEPTION 'An account lasts at most one year'; END IF;
  INSERT INTO admin_account (id, code, kind, owner_id, valid_to) VALUES (p_id, p_code, p_kind, p_owner, p_valid_to);
  INSERT INTO actor (id, kind, person_id, name, admin_account_id) VALUES (p_actor_id, 4, p_owner, p_code, p_id);
END $$;

-- As in sites.sql, with two differences. The emergency account opens through its first confirmed pair, and never handles itself.
-- And when it is the only one left, it may open an account that it made: nobody else could.
CREATE OR REPLACE FUNCTION set_admin_account(p_id bigint, p_status text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a admin_account; maker bigint;
BEGIN
  IF NOT may_account(p_id, 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  SELECT * INTO a FROM admin_account WHERE id = p_id FOR UPDATE;
  IF a.id IS NULL OR a.status = 'closed' OR p_status NOT IN ('active','paused','closed') THEN
    RAISE EXCEPTION 'That change is not possible'; END IF;
  IF a.kind = 'emergency' THEN
    PERFORM need_emergency_admin('update');
    IF p_status = 'active' AND NOT EXISTS (SELECT 1 FROM emergency_pair WHERE account_id = p_id AND confirmed_by IS NOT NULL AND removed_at IS NULL) THEN
      RAISE EXCEPTION 'The account needs a confirmed pair of keys'; END IF;
  END IF;
  IF p_status = 'active' THEN
    SELECT person_id INTO maker FROM actor WHERE id = a.created_by;
    IF me() = a.owner_id OR (a.status = 'pending' AND me() IS NOT DISTINCT FROM maker AND NOT emergency_alone()) THEN
      RAISE EXCEPTION 'A second person must approve the account'; END IF;
  ELSE
    UPDATE admin_session SET ended_at = now() WHERE account_id = p_id AND ended_at IS NULL;
  END IF;
  UPDATE admin_account SET status = p_status,
         approved_by = CASE WHEN p_status = 'active' THEN me() ELSE approved_by END WHERE id = p_id;
END $$;

-- As in admin_accounts.sql, with two differences. The emergency account has the role in emergency_policy everywhere, for as long as
-- the account lasts, and only through confirm_emergency_pair(): the row rules stop a direct insert. And when it is the only one
-- left, it may confirm a right that it gave.
CREATE OR REPLACE FUNCTION check_admin_right() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r data_role; a admin_account; giver bigint; u bigint := me();   -- empty for the owner's setup
BEGIN
  SELECT * INTO r FROM data_role WHERE id = NEW.role_id;
  SELECT * INTO a FROM admin_account WHERE id = NEW.account_id;
  IF TG_OP = 'INSERT' THEN
    IF a.kind = 'emergency' THEN
      IF NEW.role_id IS DISTINCT FROM (SELECT role_id FROM emergency_policy) OR a.status <> 'active' OR NEW.approved_by IS NULL THEN
        RAISE EXCEPTION 'The emergency account gets its right with its first pair of keys'; END IF;
      RETURN NEW;
    END IF;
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
    IF u = a.owner_id OR (u = giver AND NOT emergency_alone()) THEN
      RAISE EXCEPTION 'The person who gives or receives the right cannot confirm it'; END IF;
    IF NOT may_give(NEW.role_id, NEW.location_id) THEN RAISE EXCEPTION 'You are not allowed to confirm this right'; END IF;
    NEW.approved_at := now();
  END IF;
  RETURN NEW;
END $$;

------------------------------------------------------------------ Row rules and rights
ALTER TABLE emergency_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE emergency_pair   ENABLE ROW LEVEL SECURITY;
ALTER TABLE emergency_key    ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON emergency_policy FOR SELECT TO app_admin USING (may_everywhere('admin','read'));
CREATE POLICY p_read ON emergency_pair   FOR SELECT TO app_admin USING (may_everywhere('admin','read'));
CREATE POLICY p_read ON emergency_key    FOR SELECT TO app_admin USING (may_everywhere('admin','read'));
REVOKE ALL ON emergency_policy, emergency_pair, emergency_key FROM PUBLIC;
GRANT SELECT ON emergency_policy, emergency_pair, emergency_key TO app_admin;

-- Before anyone has signed in, the portal needs the public key of the credential that the browser sent, and nothing else
CREATE FUNCTION emergency_key_for(p_cred bytea) RETURNS TABLE (account_id bigint, pair_id bigint, public_key bytea, sign_count bigint, other_key bytea)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT p.account_id, p.id, k.public_key, k.sign_count, o.credential_id
    FROM emergency_key k JOIN emergency_pair p ON p.id = k.pair_id JOIN emergency_key o ON o.pair_id = p.id AND o.id <> k.id
    JOIN admin_account a ON a.id = p.account_id AND a.status = 'active'
   WHERE k.credential_id = p_cred AND p.confirmed_by IS NOT NULL AND p.removed_at IS NULL;
$$;

REVOKE ALL ON FUNCTION need_emergency_admin(text), emergency_alone(), emergency_later(), add_emergency_account(bigint,bigint,text,bigint),
  add_emergency_pair(bigint,bigint,bigint,bytea,bytea,bigint,text,bigint,bytea,bytea,bigint,text), confirm_emergency_pair(bigint,bigint),
  remove_emergency_pair(bigint), open_emergency_session(bigint,bytea,bytea,text), emergency_key_used(bytea,bigint), emergency_key_for(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION emergency_later(), add_emergency_account(bigint,bigint,text,bigint),
  add_emergency_pair(bigint,bigint,bigint,bytea,bytea,bigint,text,bigint,bytea,bytea,bigint,text), confirm_emergency_pair(bigint,bigint),
  remove_emergency_pair(bigint), open_emergency_session(bigint,bytea,bytea,text), emergency_key_used(bytea,bigint), emergency_key_for(bytea) TO app_admin;
COMMIT;
