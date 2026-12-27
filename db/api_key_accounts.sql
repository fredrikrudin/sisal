-- Documentation: api_key_accounts.md
-- CENTRAL database: people outside register for API keys by themselves, and every key can ask if a card is active, yes or no (PostgreSQL 15+)
-- Run after api_keys.sql, as the owner of the tables.
--
-- As there, the application makes the keys and links, and checks the passkeys. The same rules for the demo are in web/sisal_web/api_keys.py.
BEGIN;

-- 38 api_keys made this list
ALTER TABLE mail_log DROP CONSTRAINT mail_log_kind_check, ADD CONSTRAINT mail_log_kind_check
  CHECK (kind IN ('ticket','notice','cancelled','test','consent','reply','invitation','invitation_cancelled','site_alarm','key_invite','key_passkey','key_account','key_access'));

-- Also no right at all: the key can still ask if a card is active, which needs none
CREATE OR REPLACE FUNCTION valid_key_scopes(p text[]) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT COALESCE(p <@ ARRAY['verify','reason','permit_clearance','vehicles','guests'] AND (NOT 'reason' = ANY (p) OR 'verify' = ANY (p)), false);
$$;

----------------------------------------------------------------- Tables
CREATE TABLE key_policy (                                        -- exactly one row
  id           boolean PRIMARY KEY DEFAULT true CHECK (id),
  registration boolean NOT NULL DEFAULT true                     -- may people register by themselves?
);
INSERT INTO key_policy DEFAULT VALUES;

CREATE TABLE key_registration (                                  -- somebody who has not confirmed the address yet. Deleted after 24 hours
  id         bigint       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  link_hash  bytea        NOT NULL UNIQUE CHECK (octet_length(link_hash) = 32),
  public_ref uuid         NOT NULL,                              -- the place in the encryption
  name_enc   bytea        NOT NULL,
  email_enc  bytea        NOT NULL,
  email_bidx bytea        NOT NULL UNIQUE,                       -- only the latest link works
  key_id     smallint     NOT NULL,
  company    varchar(100) NOT NULL CHECK (length(trim(company)) >= 2),
  expires_at timestamptz  NOT NULL
);

ALTER TABLE key_holder                                           -- what the keys may do that the holder makes, besides yes or no
  ADD scopes      text[]   NOT NULL DEFAULT '{}' CHECK (valid_key_scopes(scopes)),
  ADD sites       bigint[] CHECK (cardinality(sites) > 0),       -- empty (NULL) with scopes = every site
  ADD valid_to    date,                                          -- the last day of that access
  ADD wanted      text[]   NOT NULL DEFAULT '{}' CHECK (valid_key_scopes(wanted)),        -- what they have asked for
  ADD purpose_enc bytea,                                         -- and why
  ADD CONSTRAINT key_holder_access CHECK (CASE WHEN scopes = '{}' THEN sites IS NULL AND valid_to IS NULL ELSE valid_to IS NOT NULL END);

ALTER TABLE api_key
  ADD own boolean NOT NULL DEFAULT false;                        -- made by its holder: has the access of the holder

----------------------------------------------------------------- For the functions below only
-- Has the admin the setup right at any site?
CREATE FUNCTION may_setup_somewhere() RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT may_everywhere('admin', 'update') OR EXISTS (SELECT 1 FROM location l WHERE site_of(l.id) = l.id AND may_at('admin', 'update', l.id));
$$;

-- Give the keys that a holder made the access of the holder
CREATE FUNCTION spread_key_access(p_holder bigint) RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE api_key k SET scopes = h.scopes, sites = h.sites FROM key_holder h
   WHERE h.id = p_holder AND k.holder_id = h.id AND k.own AND k.revoked_at IS NULL AND (k.scopes, k.sites) IS DISTINCT FROM (h.scopes, h.sites);
$$;

----------------------------------------------------------------- The public page
CREATE FUNCTION key_registration_open() RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$ SELECT registration FROM key_policy $$;

-- Somebody registers. False when the address already has an account: send another mail then, and give the page the same answer
CREATE FUNCTION register_for_keys(p_link_hash bytea, p_ref uuid, p_name_enc bytea, p_email_enc bytea, p_email_bidx bytea, p_key_id smallint, p_company text)
RETURNS boolean LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT key_registration_open() THEN RAISE EXCEPTION 'Registration is closed'; END IF;
  LOCK TABLE key_registration IN SHARE ROW EXCLUSIVE MODE;       -- for the count
  DELETE FROM key_registration WHERE email_bidx = p_email_bidx OR expires_at <= now();
  IF EXISTS (SELECT 1 FROM key_holder WHERE email_bidx = p_email_bidx) THEN RETURN false; END IF;
  IF (SELECT count(*) FROM key_registration) >= 200 THEN RAISE EXCEPTION 'Too many are registering now'; END IF;
  INSERT INTO key_registration (link_hash, public_ref, name_enc, email_enc, email_bidx, key_id, company, expires_at)
  VALUES (p_link_hash, p_ref, p_name_enc, p_email_enc, p_email_bidx, p_key_id, trim(p_company), now() + interval '24 hours');
  RETURN true;
END $$;

-- A registration that can still be confirmed, by the hash of its link
CREATE FUNCTION key_registration_by_link(p_link_hash bytea) RETURNS TABLE (public_ref uuid, name_enc bytea, email_enc bytea, key_id smallint, company varchar, expires_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT public_ref, name_enc, email_enc, key_id, company, expires_at FROM key_registration WHERE link_hash = p_link_hash AND expires_at > now();
$$;

-- Confirm it with a passkey that the application has just checked. The name and the address are encrypted again, for their new place. Returns the holder
CREATE FUNCTION confirm_key_registration(p_link_hash bytea, p_ref uuid, p_name_enc bytea, p_email_enc bytea, p_key_id smallint, p_credential bytea,
  p_public_key bytea, p_sign_count bigint) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r key_registration; h bigint;
BEGIN
  DELETE FROM key_registration WHERE link_hash = p_link_hash AND expires_at > now() RETURNING * INTO r;
  IF r.id IS NULL THEN RAISE EXCEPTION 'The link does not work'; END IF;
  IF EXISTS (SELECT 1 FROM key_holder WHERE email_bidx = r.email_bidx) THEN RAISE EXCEPTION 'Sign in with the passkey'; END IF;
  INSERT INTO key_holder (public_ref, name_enc, email_enc, email_bidx, key_id, company)
  VALUES (p_ref, p_name_enc, p_email_enc, r.email_bidx, p_key_id, r.company) RETURNING id INTO h;
  INSERT INTO key_holder_passkey (credential_id, holder_id, public_key, sign_count) VALUES (p_credential, h, p_public_key, p_sign_count);
  PERFORM log_key('registered for API keys', 'key-holder:' || h, 'the address is confirmed', NULL);
  RETURN h;
END $$;

-- A holder makes a key, with the access that they have now. It lasts a year
CREATE FUNCTION make_own_key(p_holder bigint, p_name text, p_hash bytea) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h key_holder; i bigint;
BEGIN
  SELECT * INTO h FROM key_holder WHERE id = p_holder FOR UPDATE;
  IF h.id IS NULL THEN RAISE EXCEPTION 'No such person'; END IF;
  IF (SELECT count(*) FROM api_key k WHERE k.holder_id = p_holder AND k.own AND key_works(k)) >= 10 THEN RAISE EXCEPTION 'You can have 10 keys'; END IF;
  INSERT INTO api_key (name, key_hash, scopes, sites, valid_to, holder_id, own)
  VALUES (trim(p_name), p_hash, h.scopes, h.sites, (now() AT TIME ZONE 'Europe/Stockholm')::date + 365, p_holder, true) RETURNING id INTO i;
  UPDATE key_holder SET idle_since = NULL WHERE id = p_holder AND idle_since IS NOT NULL;
  PERFORM log_key('API key created', 'key-holder:' || p_holder, format('%s (%s)', trim(p_name), COALESCE(NULLIF(array_to_string(h.scopes, ', '), ''), 'yes or no only')), h.sites);
  RETURN i;
END $$;

-- A holder asks for more than yes or no. It gives nothing until an admin has decided
CREATE FUNCTION ask_for_key_access(p_holder bigint, p_scopes text[], p_purpose_enc bytea) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF p_purpose_enc IS NULL OR COALESCE(cardinality(p_scopes), 0) = 0 THEN RAISE EXCEPTION 'Choose what you need, and write why'; END IF;
  UPDATE key_holder SET wanted = p_scopes, purpose_enc = p_purpose_enc WHERE id = p_holder;
  IF NOT FOUND THEN RAISE EXCEPTION 'No such person'; END IF;
  PERFORM log_key('asked for API access', 'key-holder:' || p_holder, array_to_string(p_scopes, ', '), NULL);
END $$;

DROP FUNCTION holder_keys(bigint);                               -- it gets a column more, own, and the access of today
CREATE FUNCTION holder_keys(p_holder bigint) RETURNS TABLE (id bigint, name varchar, own boolean, scopes text[], sites text[], status text, valid_to date, created_at timestamptz,
  reissued_at timestamptz, old_until timestamptz, last_used timestamptz, calls bigint) LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT k.id, k.name, k.own, k.scopes, CASE WHEN k.sites IS NOT NULL THEN ARRAY(SELECT l.name::text FROM location l WHERE l.id = ANY (k.sites) ORDER BY l.name) END,
         CASE WHEN k.revoked_at IS NOT NULL THEN 'revoked' WHEN key_works(k) THEN 'active' ELSE 'expired' END, k.valid_to, k.created_at, k.reissued_at,
         CASE WHEN k.old_until > now() THEN k.old_until END, u.last_used, COALESCE(u.calls, 0)
    FROM api_key k LEFT JOIN api_key_use u ON u.key_id = k.id WHERE k.holder_id = p_holder ORDER BY k.created_at DESC, k.id DESC;
$$;

----------------------------------------------------------------- The admins
CREATE FUNCTION set_key_registration(p_on boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_everywhere('admin', 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  UPDATE key_policy SET registration = p_on;
  PERFORM log_key('registration for API keys ' || CASE WHEN p_on THEN 'opened' ELSE 'closed' END, NULL, NULL, NULL);
END $$;

-- Decide what the keys may do that a holder makes, and where. Counts at the next call, and answers what they asked for. Without rights only yes or no is left
CREATE FUNCTION set_key_access(p_holder bigint, p_scopes text[], p_sites bigint[], p_valid_to date) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h key_holder; gives boolean := COALESCE(cardinality(p_scopes), 0) > 0;
BEGIN
  SELECT * INTO h FROM key_holder WHERE id = p_holder FOR UPDATE;
  IF h.id IS NULL OR NOT (may_everywhere('admin', 'update') OR (may_setup_somewhere() AND (h.wanted <> '{}' OR (h.scopes <> '{}' AND may_at_sites('update', h.sites))
       OR EXISTS (SELECT 1 FROM api_key WHERE holder_id = p_holder AND may_at_sites('update', sites))))) THEN RAISE EXCEPTION 'No such person'; END IF;
  IF h.scopes <> '{}' AND NOT may_at_sites('update', h.sites) THEN RAISE EXCEPTION 'This person has access at other sites'; END IF;
  IF gives THEN
    IF NOT may_at_sites('update', p_sites) THEN RAISE EXCEPTION 'Not allowed'; END IF;
    IF p_valid_to IS NULL OR p_valid_to NOT BETWEEN current_date AND current_date + 730 THEN RAISE EXCEPTION 'The last day must be from today and at most 730 days ahead'; END IF;
  ELSIF h.scopes = '{}' AND NOT may_everywhere('admin', 'update') THEN
    RAISE EXCEPTION 'Another site may want to answer';           -- so an admin of one site cannot say no for all
  END IF;
  UPDATE key_holder SET scopes = CASE WHEN gives THEN p_scopes ELSE '{}' END, sites = CASE WHEN gives THEN p_sites END, valid_to = CASE WHEN gives THEN p_valid_to END,
         wanted = '{}', purpose_enc = NULL WHERE id = p_holder;
  PERFORM spread_key_access(p_holder);
  PERFORM log_key('API access changed', NULL, format('key-holder:%s: %s', p_holder, CASE WHEN gives THEN array_to_string(p_scopes, ', ') || ', to ' || p_valid_to ELSE 'yes or no only' END),
                  CASE WHEN gives THEN p_sites ELSE h.sites END);
END $$;

-- As in api_keys, but not for a key that its holder made: change the access of the holder instead
ALTER FUNCTION change_api_key(bigint,text,text[],bigint[],date) RENAME TO change_given_key;
REVOKE ALL ON FUNCTION change_given_key(bigint,text,text[],bigint[],date) FROM app_admin;
CREATE FUNCTION change_api_key(p_key bigint, p_name text, p_scopes text[], p_sites bigint[], p_valid_to date) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF (my_api_key(p_key)).own THEN RAISE EXCEPTION 'The holder made this key'; END IF;
  PERFORM change_given_key(p_key, p_name, p_scopes, p_sites, p_valid_to);
END $$;

-- As in api_keys, and the access of the holder counts as well as their keys. Used when they are removed or get a new passkey
CREATE OR REPLACE FUNCTION my_key_holder(p_holder bigint) RETURNS key_holder LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h key_holder;
BEGIN
  SELECT * INTO h FROM key_holder WHERE id = p_holder FOR UPDATE;
  IF h.id IS NULL OR NOT (may_everywhere('admin', 'update') OR (h.scopes <> '{}' AND may_at_sites('update', h.sites))
     OR EXISTS (SELECT 1 FROM api_key WHERE holder_id = p_holder AND may_at_sites('update', sites))) THEN RAISE EXCEPTION 'No such person'; END IF;
  IF (h.scopes <> '{}' AND NOT may_at_sites('update', h.sites))
     OR EXISTS (SELECT 1 FROM api_key WHERE holder_id = p_holder AND revoked_at IS NULL AND NOT may_at_sites('update', sites))
     OR EXISTS (SELECT 1 FROM key_invite WHERE email_bidx = h.email_bidx AND outcome IS NULL AND NOT may_at_sites('update', sites)) THEN
    RAISE EXCEPTION 'This person also has keys at other sites'; END IF;
  RETURN h;
END $$;

----------------------------------------------------------------- The API, and every hour
-- As in api_keys. A key that its holder made loses its rights when their access ends, also before the hourly job has come round
CREATE OR REPLACE FUNCTION use_api_key(p_hash bytea) RETURNS TABLE (id bigint, name varchar, scopes text[], sites bigint[]) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key;
BEGIN
  SELECT * INTO k FROM api_key a WHERE (a.key_hash = p_hash OR (a.old_hash = p_hash AND a.old_until > now())) AND key_works(a);
  IF k.id IS NULL THEN RETURN; END IF;
  INSERT INTO api_key_use AS u VALUES (k.id, now(), 1) ON CONFLICT (key_id) DO UPDATE SET last_used = now(), calls = u.calls + 1;
  IF k.own AND EXISTS (SELECT 1 FROM key_holder h WHERE h.id = k.holder_id AND h.valid_to < (now() AT TIME ZONE 'Europe/Stockholm')::date) THEN
    k.scopes := '{}'; k.sites := NULL;
  END IF;
  RETURN QUERY SELECT k.id, k.name, k.scopes, k.sites;
END $$;

-- Take back access whose last day has passed. The keys can still ask if a card is active
CREATE FUNCTION end_old_key_access() RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h key_holder; n int := 0;
BEGIN
  FOR h IN SELECT * FROM key_holder WHERE valid_to < (now() AT TIME ZONE 'Europe/Stockholm')::date FOR UPDATE LOOP
    UPDATE key_holder SET scopes = '{}', sites = NULL, valid_to = NULL WHERE id = h.id;
    PERFORM spread_key_access(h.id);
    PERFORM log_security_event('system', 'API access ended', 'ok', 'system', p_detail => format('key-holder:%s: the last day has passed', h.id),
                               p_place => CASE WHEN cardinality(h.sites) = 1 THEN h.sites[1] END);
    n := n + 1;
  END LOOP;
  RETURN n;
END $$;

-- Delete registrations that nobody confirmed
CREATE FUNCTION delete_old_key_registrations() RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n int;
BEGIN
  DELETE FROM key_registration WHERE expires_at <= now();
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

------------------------------------------------------------------ Row rules
ALTER TABLE key_registration ENABLE ROW LEVEL SECURITY;           -- no rule: only the functions reach it
ALTER TABLE key_policy       ENABLE ROW LEVEL SECURITY;
DROP POLICY p_read ON key_holder;
CREATE POLICY p_read ON key_holder FOR SELECT TO app_admin USING (may_everywhere('admin', 'update')
  OR EXISTS (SELECT 1 FROM api_key k WHERE k.holder_id = key_holder.id)
  OR (wanted <> '{}' AND may_setup_somewhere())                  -- any site can answer somebody who asks
  OR (scopes <> '{}' AND may_at_sites('update', sites)));
REVOKE ALL ON key_registration, key_policy FROM PUBLIC;
GRANT SELECT (own) ON api_key TO app_admin;
GRANT SELECT (scopes, sites, valid_to, wanted, purpose_enc) ON key_holder TO app_admin;

REVOKE ALL ON FUNCTION may_setup_somewhere(), spread_key_access(bigint), key_registration_open(), register_for_keys(bytea,uuid,bytea,bytea,bytea,smallint,text),
  key_registration_by_link(bytea), confirm_key_registration(bytea,uuid,bytea,bytea,smallint,bytea,bytea,bigint), make_own_key(bigint,text,bytea), ask_for_key_access(bigint,text[],bytea),
  holder_keys(bigint), set_key_registration(boolean), set_key_access(bigint,text[],bigint[],date), change_api_key(bigint,text,text[],bigint[],date), end_old_key_access(),
  delete_old_key_registrations() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION key_registration_open(), register_for_keys(bytea,uuid,bytea,bytea,bytea,smallint,text), key_registration_by_link(bytea),
  confirm_key_registration(bytea,uuid,bytea,bytea,smallint,bytea,bytea,bigint), make_own_key(bigint,text,bytea), ask_for_key_access(bigint,text[],bytea), holder_keys(bigint) TO app_user;
GRANT EXECUTE ON FUNCTION may_setup_somewhere(), set_key_registration(boolean), set_key_access(bigint,text[],bigint[],date), change_api_key(bigint,text,text[],bigint[],date) TO app_admin;
GRANT EXECUTE ON FUNCTION end_old_key_access(), delete_old_key_registrations() TO app_sync;
COMMIT;
