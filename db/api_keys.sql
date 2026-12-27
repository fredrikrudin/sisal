-- Documentation: api_keys.md
-- CENTRAL database: API keys with access rights and sites, invitations, and the people outside who look after keys (PostgreSQL 15+)
-- Run after site_staff.sql, as the owner of the tables.
--
-- The application makes the keys and links, and gives the database only their SHA-256. It also checks the passkeys: the functions
-- for app_user trust that the holder has signed in. The same rules for the demo are in web/sisal_web/api_keys.py.
BEGIN;

-- The whole list, also 'site_alarm' from script 37
ALTER TABLE mail_log DROP CONSTRAINT mail_log_kind_check, ADD CONSTRAINT mail_log_kind_check
  CHECK (kind IN ('ticket','notice','cancelled','test','consent','reply','invitation','invitation_cancelled','site_alarm','key_invite','key_passkey'));

-- What a key can be allowed to do. 'reason' means nothing without 'verify'
CREATE FUNCTION valid_key_scopes(p text[]) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT COALESCE(cardinality(p) > 0 AND p <@ ARRAY['verify','reason','permit_clearance','vehicles','guests']
                  AND (NOT 'reason' = ANY (p) OR 'verify' = ANY (p)), false);
$$;

----------------------------------------------------------------- Tables
CREATE TABLE key_holder (                                       -- somebody outside: no person, and no account
  id         bigint       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name_enc   bytea        NOT NULL,
  email_enc  bytea        NOT NULL,
  email_bidx bytea        NOT NULL UNIQUE,                      -- blind index of the address in lower case
  key_id     smallint     NOT NULL,
  company    varchar(100) NOT NULL CHECK (length(trim(company)) >= 2),
  idle_since timestamptz                                        -- when the last working key ended
);

CREATE TABLE key_holder_passkey (
  credential_id bytea       PRIMARY KEY,
  holder_id     bigint      NOT NULL REFERENCES key_holder(id) ON DELETE CASCADE,
  public_key    bytea       NOT NULL,
  sign_count    bigint      NOT NULL DEFAULT 0,
  created_at    timestamptz NOT NULL DEFAULT now(),
  last_used     timestamptz
);
CREATE INDEX ix_key_holder_passkey ON key_holder_passkey (holder_id);

CREATE TABLE api_key (
  id          bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name        varchar(60) NOT NULL CHECK (length(trim(name)) >= 3),
  key_hash    bytea       NOT NULL UNIQUE CHECK (octet_length(key_hash) = 32),
  scopes      text[]      NOT NULL CHECK (valid_key_scopes(scopes)),
  sites       bigint[]    CHECK (cardinality(sites) > 0),        -- location ids. Empty (NULL) = every site, also new ones
  valid_to    date,                                              -- the last day. Empty = until it is revoked
  holder_id   bigint      REFERENCES key_holder(id) ON DELETE SET NULL,          -- empty = the admins look after it
  reissued_at timestamptz,
  old_hash    bytea       UNIQUE CHECK (octet_length(old_hash) = 32),            -- the key before, which works until old_until
  old_until   timestamptz,
  revoked_at  timestamptz,
  CHECK ((old_hash IS NULL) = (old_until IS NULL)),
  CHECK (revoked_at IS NULL OR old_hash IS NULL),
  CHECK (holder_id IS NULL OR valid_to IS NOT NULL)
);
CREATE INDEX ix_api_key_holder ON api_key (holder_id);

CREATE TABLE api_key_use (                                       -- apart, so that a call does not write history
  key_id    bigint      PRIMARY KEY REFERENCES api_key(id),
  last_used timestamptz NOT NULL,
  calls     bigint      NOT NULL
);

CREATE TABLE key_invite (
  id         bigint       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind       varchar(7)   NOT NULL CHECK (kind IN ('key','passkey')),            -- passkey: a new one for an existing holder
  link_hash  bytea        NOT NULL UNIQUE CHECK (octet_length(link_hash) = 32),
  name_enc   bytea        NOT NULL,
  email_enc  bytea        NOT NULL,
  email_bidx bytea        NOT NULL,
  key_id     smallint     NOT NULL,
  company    varchar(100) NOT NULL,
  key_name   varchar(60),
  scopes     text[],
  sites      bigint[]     CHECK (cardinality(sites) > 0),
  days       smallint     CHECK (days BETWEEN 1 AND 730),        -- how long the key lasts, from the sign-up
  holder_id  bigint       REFERENCES key_holder(id) ON DELETE CASCADE,
  account_id bigint       NOT NULL REFERENCES admin_account(id), -- who sent it last
  expires_at timestamptz  NOT NULL,
  ended_at   timestamptz,
  outcome    varchar(9)   CHECK (outcome IN ('used','withdrawn')),
  CHECK ((ended_at IS NULL) = (outcome IS NULL)),
  CHECK (kind = 'passkey' OR (length(trim(key_name)) >= 3 AND valid_key_scopes(scopes) AND days IS NOT NULL AND holder_id IS NULL)),
  CHECK (kind = 'key' OR holder_id IS NOT NULL)
);
CREATE INDEX ix_key_invite_email ON key_invite (email_bidx);

-------------------------------- UUID, date and actor as everywhere. History only for the keys: the other two hold personal data that is deleted
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['key_holder','api_key','key_invite'] LOOP
    EXECUTE format('ALTER TABLE %I ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE, ADD created_at timestamptz NOT NULL,
      ADD created_by bigint NOT NULL REFERENCES actor(id), ADD updated_at timestamptz, ADD updated_by bigint REFERENCES actor(id), ADD row_version int NOT NULL', t);
    EXECUTE format('CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION stamp_row()', t);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
  END LOOP;
END $$;
CREATE TRIGGER trg_history AFTER INSERT OR UPDATE ON api_key FOR EACH ROW EXECUTE FUNCTION log_change();

----------------------------------------------------------------- Who may do what
-- May I do this at all of these sites? Empty is every site
CREATE FUNCTION may_at_sites(p_action text, p_sites bigint[]) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN p_sites IS NULL THEN may_everywhere('admin', p_action)
              ELSE cardinality(p_sites) > 0 AND (SELECT bool_and(COALESCE(site_of(x) = x, false) AND may_at('admin', p_action, x)) FROM unnest(p_sites) x) END;
$$;

-- Could this admin still send an invitation to these sites? Otherwise somebody who leaves would leave a way in
CREATE FUNCTION inviter_ok(p_account bigint, p_sites bigint[]) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  WITH places AS (
    SELECT DISTINCT t.descendant_id AS id FROM active_rights(p_account) g JOIN location_tree t ON t.ancestor_id = g.location_id
     WHERE EXISTS (SELECT 1 FROM data_role_permission p WHERE p.role_id IN (SELECT effective_data_roles(g.role_id)) AND p.class_code = 'admin' AND p.action = 'update'))
  SELECT EXISTS (SELECT 1 FROM admin_account a WHERE a.id = p_account AND a.status = 'active' AND now() < a.valid_to
                    AND NOT EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = a.owner_id AND b.lifted_at IS NULL))
     AND NOT EXISTS (SELECT 1 FROM unnest(COALESCE(p_sites, ARRAY(SELECT id FROM location WHERE parent_id IS NULL))) x WHERE x NOT IN (SELECT id FROM places));
$$;

CREATE FUNCTION key_works(k api_key) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT k.revoked_at IS NULL AND (k.valid_to IS NULL OR k.valid_to >= (now() AT TIME ZONE 'Europe/Stockholm')::date);
$$;

-- For the functions below only: write what happened. With one site, its own admins can read the entry
CREATE FUNCTION log_key(p_event text, p_who text, p_detail text, p_sites bigint[]) RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT log_security_event('admin', p_event, 'ok', COALESCE(p_who, (SELECT code FROM admin_account WHERE id = my_account())),
                            p_detail => p_detail, p_place => CASE WHEN cardinality(p_sites) = 1 THEN p_sites[1] END);
$$;

-- For the functions below only: a key that I may change, locked. It must not have been revoked
CREATE FUNCTION my_api_key(p_key bigint) RETURNS api_key LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key;
BEGIN
  SELECT * INTO k FROM api_key WHERE id = p_key AND revoked_at IS NULL FOR UPDATE;
  IF k.id IS NULL OR NOT may_at_sites('update', k.sites) THEN RAISE EXCEPTION 'No such key'; END IF;
  RETURN k;
END $$;

-- For the functions below only: replace the hash. The old key works for some hours more, and one that was already on its way out stops
CREATE FUNCTION replace_key(k api_key, p_hash bytea, p_overlap int) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF p_overlap IS NULL OR p_overlap NOT IN (0, 24, 168) THEN RAISE EXCEPTION 'Choose how long the old key works'; END IF;
  IF NOT key_works(k) THEN RAISE EXCEPTION 'The key has ended'; END IF;
  UPDATE api_key SET key_hash = p_hash, reissued_at = now(), old_hash = CASE WHEN p_overlap > 0 THEN k.key_hash END,
         old_until = CASE WHEN p_overlap > 0 THEN now() + make_interval(hours => p_overlap) END WHERE id = k.id;
END $$;

------------------------------------------------------------ The admins: keys
CREATE FUNCTION add_api_key(p_name text, p_hash bytea, p_scopes text[], p_sites bigint[], p_valid_to date) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint;
BEGIN
  IF NOT may_at_sites('update', p_sites) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF p_valid_to NOT BETWEEN current_date AND current_date + 730 THEN RAISE EXCEPTION 'The last day must be from today and at most 730 days ahead'; END IF;
  INSERT INTO api_key (name, key_hash, scopes, sites, valid_to) VALUES (trim(p_name), p_hash, p_scopes, p_sites, p_valid_to) RETURNING id INTO i;
  PERFORM log_key('API key added', NULL, format('%s (%s)', trim(p_name), array_to_string(p_scopes, ', ')), p_sites);
  RETURN i;
END $$;

-- Name, access rights, sites and last day. Counts at the next call
CREATE FUNCTION change_api_key(p_key bigint, p_name text, p_scopes text[], p_sites bigint[], p_valid_to date) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key := my_api_key(p_key);
BEGIN
  IF NOT may_at_sites('update', p_sites) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF p_valid_to IS DISTINCT FROM k.valid_to AND p_valid_to NOT BETWEEN current_date AND current_date + 730 THEN
    RAISE EXCEPTION 'The last day must be from today and at most 730 days ahead'; END IF;
  UPDATE api_key SET name = trim(p_name), scopes = p_scopes, sites = p_sites, valid_to = p_valid_to WHERE id = p_key;
  PERFORM log_key('API key changed', NULL, format('%s (%s) -> %s (%s)', k.name, array_to_string(k.scopes, ', '), trim(p_name), array_to_string(p_scopes, ', ')), p_sites);
END $$;

-- Only for a key without a holder: nobody else than the holder ever sees theirs
CREATE FUNCTION reissue_api_key(p_key bigint, p_hash bytea, p_overlap int) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key := my_api_key(p_key);
BEGIN
  IF k.holder_id IS NOT NULL THEN RAISE EXCEPTION 'Only the holder can get a new key'; END IF;
  PERFORM replace_key(k, p_hash, p_overlap);
  PERFORM log_key('API key reissued', NULL, k.name, k.sites);
END $$;

CREATE FUNCTION revoke_api_key(p_key bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key := my_api_key(p_key);
BEGIN
  UPDATE api_key SET revoked_at = now(), old_hash = NULL, old_until = NULL WHERE id = p_key;
  PERFORM log_key('API key revoked', NULL, k.name, k.sites);
END $$;

----------------------------------------------------- The admins: invitations and holders
CREATE FUNCTION invite_to_key(p_link_hash bytea, p_name_enc bytea, p_email_enc bytea, p_email_bidx bytea, p_key_id smallint, p_company text,
  p_key_name text, p_scopes text[], p_sites bigint[], p_days int) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint;
BEGIN
  IF NOT may_at_sites('update', p_sites) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  INSERT INTO key_invite (kind, link_hash, name_enc, email_enc, email_bidx, key_id, company, key_name, scopes, sites, days, account_id, expires_at)
  VALUES ('key', p_link_hash, p_name_enc, p_email_enc, p_email_bidx, p_key_id, trim(p_company), trim(p_key_name), p_scopes, p_sites, p_days, my_account(),
          now() + interval '7 days') RETURNING id INTO i;
  PERFORM log_key('invited to an API key', NULL, format('invitation %s: %s (%s), %s days', i, trim(p_key_name), array_to_string(p_scopes, ', '), p_days), p_sites);
  RETURN i;
END $$;

-- For the functions below only: an invitation that I may handle, locked, neither used nor withdrawn
CREATE FUNCTION my_key_invite(p_invite bigint) RETURNS key_invite LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i key_invite;
BEGIN
  SELECT * INTO i FROM key_invite WHERE id = p_invite AND outcome IS NULL FOR UPDATE;
  IF i.id IS NULL OR NOT may_at_sites('update', i.sites) THEN RAISE EXCEPTION 'No such invitation'; END IF;
  RETURN i;
END $$;

-- A new link with a new time. The old link stops working
CREATE FUNCTION renew_key_invite(p_invite bigint, p_link_hash bytea) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i key_invite := my_key_invite(p_invite);
BEGIN
  UPDATE key_invite SET link_hash = p_link_hash, account_id = my_account(), expires_at = now() + CASE i.kind WHEN 'key' THEN interval '7 days' ELSE interval '1 day' END
   WHERE id = p_invite;
  PERFORM log_key('invitation to an API key sent again', NULL, 'invitation ' || p_invite, i.sites);
END $$;

CREATE FUNCTION withdraw_key_invite(p_invite bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i key_invite := my_key_invite(p_invite);
BEGIN
  UPDATE key_invite SET outcome = 'withdrawn', ended_at = now() WHERE id = p_invite;
  PERFORM log_key('invitation to an API key withdrawn', NULL, 'invitation ' || p_invite, i.sites);
END $$;

-- For the functions below only: a holder with keys and invitations at my sites only, locked. An admin of one site must not cut off another
CREATE FUNCTION my_key_holder(p_holder bigint) RETURNS key_holder LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h key_holder;
BEGIN
  SELECT * INTO h FROM key_holder WHERE id = p_holder FOR UPDATE;
  IF h.id IS NULL OR NOT (may_everywhere('admin', 'update') OR EXISTS (SELECT 1 FROM api_key WHERE holder_id = p_holder AND may_at_sites('update', sites))) THEN
    RAISE EXCEPTION 'No such person'; END IF;
  IF EXISTS (SELECT 1 FROM api_key WHERE holder_id = p_holder AND revoked_at IS NULL AND NOT may_at_sites('update', sites))
     OR EXISTS (SELECT 1 FROM key_invite WHERE email_bidx = h.email_bidx AND outcome IS NULL AND NOT may_at_sites('update', sites)) THEN
    RAISE EXCEPTION 'This person also has keys at other sites'; END IF;
  RETURN h;
END $$;

-- For a holder who has lost their passkey. The old one works until the link is used
CREATE FUNCTION invite_to_passkey(p_holder bigint, p_link_hash bytea) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h key_holder := my_key_holder(p_holder); i bigint; places bigint[];
BEGIN
  UPDATE key_invite SET outcome = 'withdrawn', ended_at = now() WHERE holder_id = p_holder AND outcome IS NULL;
  IF NOT EXISTS (SELECT 1 FROM api_key WHERE holder_id = p_holder AND revoked_at IS NULL AND sites IS NULL) THEN
    SELECT array_agg(DISTINCT x ORDER BY x) INTO places FROM api_key, unnest(sites) x WHERE holder_id = p_holder AND revoked_at IS NULL; END IF;
  IF NOT may_at_sites('update', places) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  INSERT INTO key_invite (kind, link_hash, name_enc, email_enc, email_bidx, key_id, company, sites, holder_id, account_id, expires_at)
  VALUES ('passkey', p_link_hash, h.name_enc, h.email_enc, h.email_bidx, h.key_id, h.company, places, p_holder, my_account(), now() + interval '1 day') RETURNING id INTO i;
  PERFORM log_key('invited to a new passkey', NULL, format('key-holder:%s, invitation %s', p_holder, i), places);
  RETURN i;
END $$;

-- For the functions below only: delete the name, the address, the passkeys and the invitations. The keys stay, without a holder
CREATE FUNCTION forget_key_holder(p_holder bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  DELETE FROM key_invite WHERE holder_id = p_holder OR email_bidx = (SELECT email_bidx FROM key_holder WHERE id = p_holder);
  DELETE FROM key_holder WHERE id = p_holder;
END $$;

-- Revoke every key a person has, and forget the person. Returns how many keys were revoked
CREATE FUNCTION remove_key_holder(p_holder bigint) RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h key_holder := my_key_holder(p_holder); n int;
BEGIN
  UPDATE api_key SET revoked_at = now(), old_hash = NULL, old_until = NULL WHERE holder_id = p_holder AND revoked_at IS NULL;
  GET DIAGNOSTICS n = ROW_COUNT;
  PERFORM forget_key_holder(p_holder);
  PERFORM log_key('API key holder removed', NULL, format('key-holder:%s, %s keys revoked', p_holder, n), NULL);
  RETURN n;
END $$;

------------------------------------------------------------ The public page
-- An invitation that can still be used, by the hash of its link. known: who has this address already looks after keys
CREATE FUNCTION key_invite_by_link(p_link_hash bytea) RETURNS TABLE (id bigint, kind varchar, public_ref uuid, name_enc bytea, email_enc bytea, key_id smallint,
  company varchar, key_name varchar, scopes text[], sites text[], days smallint, expires_at timestamptz, known bigint) LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT i.id, i.kind, i.public_ref, i.name_enc, i.email_enc, i.key_id, i.company, i.key_name, i.scopes,
         CASE WHEN i.sites IS NOT NULL THEN ARRAY(SELECT l.name::text FROM location l WHERE l.id = ANY (i.sites) ORDER BY l.name) END, i.days, i.expires_at,
         COALESCE(i.holder_id, (SELECT h.id FROM key_holder h WHERE h.email_bidx = i.email_bidx))
    FROM key_invite i WHERE i.link_hash = p_link_hash AND i.outcome IS NULL AND i.expires_at > now() AND inviter_ok(i.account_id, i.sites);
$$;

-- For the functions below only: use an invitation to a key, exactly as the admin decided
CREATE FUNCTION take_key(p_holder bigint, i key_invite, p_hash bytea) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k bigint;
BEGIN
  INSERT INTO api_key (name, key_hash, scopes, sites, valid_to, holder_id)
  VALUES (i.key_name, p_hash, i.scopes, i.sites, (now() AT TIME ZONE 'Europe/Stockholm')::date + i.days, p_holder) RETURNING id INTO k;
  UPDATE key_invite SET outcome = 'used', ended_at = now() WHERE id = i.id;
  UPDATE key_holder SET idle_since = NULL WHERE id = p_holder;
  PERFORM log_key('signed up for an API key', 'key-holder:' || p_holder, format('%s (%s), invitation %s', i.key_name, array_to_string(i.scopes, ', '), i.id), i.sites);
  RETURN k;
END $$;

-- Use a link with a passkey that the application has just checked. For a new holder the name and the address are encrypted again, since
-- they are tied to the row. p_hash is not used for a new passkey. Returns the holder and the key
CREATE FUNCTION sign_up_for_key(p_link_hash bytea, p_ref uuid, p_name_enc bytea, p_email_enc bytea, p_key_id smallint, p_credential bytea, p_public_key bytea,
  p_sign_count bigint, p_hash bytea, OUT holder bigint, OUT api_key bigint) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i key_invite;
BEGIN
  SELECT * INTO i FROM key_invite WHERE link_hash = p_link_hash AND outcome IS NULL AND expires_at > now() FOR UPDATE;
  IF i.id IS NULL OR NOT inviter_ok(i.account_id, i.sites) THEN RAISE EXCEPTION 'The link does not work'; END IF;
  IF i.kind = 'passkey' THEN
    holder := i.holder_id;
    DELETE FROM key_holder_passkey WHERE holder_id = holder;
    UPDATE key_invite SET outcome = 'used', ended_at = now() WHERE id = i.id;
    PERFORM log_key('passkey replaced', 'key-holder:' || holder, 'invitation ' || i.id, i.sites);
  ELSIF EXISTS (SELECT 1 FROM key_holder WHERE email_bidx = i.email_bidx) THEN
    RAISE EXCEPTION 'Sign in with the passkey to accept the invitation';
  ELSE
    INSERT INTO key_holder (public_ref, name_enc, email_enc, email_bidx, key_id, company)
    VALUES (p_ref, p_name_enc, p_email_enc, i.email_bidx, p_key_id, i.company) RETURNING id INTO holder;
    api_key := take_key(holder, i, p_hash);
  END IF;
  INSERT INTO key_holder_passkey (credential_id, holder_id, public_key, sign_count) VALUES (p_credential, holder, p_public_key, p_sign_count);
END $$;

-- One more key for a holder who has signed in. The invitation must be to the same address
CREATE FUNCTION accept_key_invite(p_holder bigint, p_link_hash bytea, p_hash bytea) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i key_invite;
BEGIN
  SELECT * INTO i FROM key_invite WHERE link_hash = p_link_hash AND kind = 'key' AND outcome IS NULL AND expires_at > now() FOR UPDATE;
  IF i.id IS NULL OR NOT inviter_ok(i.account_id, i.sites) THEN RAISE EXCEPTION 'The link does not work'; END IF;
  IF NOT EXISTS (SELECT 1 FROM key_holder WHERE id = p_holder AND email_bidx = i.email_bidx) THEN RAISE EXCEPTION 'This invitation is for somebody else'; END IF;
  RETURN take_key(p_holder, i, p_hash);
END $$;

CREATE FUNCTION key_holder_by_credential(p_credential bytea) RETURNS TABLE (holder_id bigint, public_key bytea, sign_count bigint) LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT holder_id, public_key, sign_count FROM key_holder_passkey WHERE credential_id = p_credential;
$$;

-- After a passkey has been checked. False when the counter does not go up, which can mean a copy: refuse the sign-in
CREATE FUNCTION key_passkey_used(p_credential bytea, p_sign_count bigint) RETURNS boolean LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  UPDATE key_holder_passkey SET sign_count = p_sign_count, last_used = now() WHERE credential_id = p_credential AND (sign_count = 0 OR p_sign_count > sign_count);
  RETURN FOUND;
END $$;

CREATE FUNCTION holder_keys(p_holder bigint) RETURNS TABLE (id bigint, name varchar, scopes text[], sites text[], status text, valid_to date, created_at timestamptz,
  reissued_at timestamptz, old_until timestamptz, last_used timestamptz, calls bigint) LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT k.id, k.name, k.scopes, CASE WHEN k.sites IS NOT NULL THEN ARRAY(SELECT l.name::text FROM location l WHERE l.id = ANY (k.sites) ORDER BY l.name) END,
         CASE WHEN k.revoked_at IS NOT NULL THEN 'revoked' WHEN key_works(k) THEN 'active' ELSE 'expired' END, k.valid_to, k.created_at, k.reissued_at,
         CASE WHEN k.old_until > now() THEN k.old_until END, u.last_used, COALESCE(u.calls, 0)
    FROM api_key k LEFT JOIN api_key_use u ON u.key_id = k.id WHERE k.holder_id = p_holder ORDER BY k.created_at DESC, k.id DESC;
$$;

-- For the three functions below only: one of the holder's own keys, locked
CREATE FUNCTION holder_key(p_holder bigint, p_key bigint) RETURNS api_key LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key;
BEGIN
  SELECT * INTO k FROM api_key WHERE id = p_key AND holder_id = p_holder AND revoked_at IS NULL FOR UPDATE;
  IF k.id IS NULL THEN RAISE EXCEPTION 'No such key'; END IF;
  RETURN k;
END $$;

CREATE FUNCTION holder_reissue_key(p_holder bigint, p_key bigint, p_hash bytea, p_overlap int) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key := holder_key(p_holder, p_key);
BEGIN
  PERFORM replace_key(k, p_hash, p_overlap);
  PERFORM log_key('API key reissued', 'key-holder:' || p_holder, k.name, k.sites);
END $$;

CREATE FUNCTION holder_stop_old_key(p_holder bigint, p_key bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key := holder_key(p_holder, p_key);
BEGIN
  UPDATE api_key SET old_hash = NULL, old_until = NULL WHERE id = p_key;
  PERFORM log_key('old API key stopped', 'key-holder:' || p_holder, k.name, k.sites);
END $$;

CREATE FUNCTION holder_revoke_key(p_holder bigint, p_key bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key := holder_key(p_holder, p_key);
BEGIN
  UPDATE api_key SET revoked_at = now(), old_hash = NULL, old_until = NULL WHERE id = p_key;
  PERFORM log_key('API key revoked', 'key-holder:' || p_holder, k.name || ', by its holder', k.sites);
END $$;

------------------------------------------------------------ The API, and every hour
-- What the key in a call may do, and count the call. No row: unknown, revoked or past its last day
CREATE FUNCTION use_api_key(p_hash bytea) RETURNS TABLE (id bigint, name varchar, scopes text[], sites bigint[]) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k api_key;
BEGIN
  SELECT * INTO k FROM api_key a WHERE (a.key_hash = p_hash OR (a.old_hash = p_hash AND a.old_until > now())) AND key_works(a);
  IF k.id IS NULL THEN RETURN; END IF;
  INSERT INTO api_key_use AS u VALUES (k.id, now(), 1) ON CONFLICT (key_id) DO UPDATE SET last_used = now(), calls = u.calls + 1;
  RETURN QUERY SELECT k.id, k.name, k.scopes, k.sites;
END $$;

-- Delete invitations that ended 30 days ago, and holders without a working key for 90 days. Returns how many holders
CREATE FUNCTION delete_old_key_holders() RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h key_holder; n int := 0;
BEGIN
  DELETE FROM key_invite WHERE COALESCE(ended_at, expires_at) < now() - interval '30 days';
  FOR h IN SELECT * FROM key_holder FOR UPDATE LOOP
    IF EXISTS (SELECT 1 FROM api_key k WHERE k.holder_id = h.id AND key_works(k))
       OR EXISTS (SELECT 1 FROM key_invite i WHERE i.email_bidx = h.email_bidx AND i.outcome IS NULL AND i.expires_at > now()) THEN
      UPDATE key_holder SET idle_since = NULL WHERE id = h.id AND idle_since IS NOT NULL;
    ELSIF h.idle_since IS NULL THEN
      UPDATE key_holder SET idle_since = now() WHERE id = h.id;
    ELSIF h.idle_since < now() - interval '90 days' THEN
      PERFORM forget_key_holder(h.id);
      PERFORM log_security_event('system', 'API key holder deleted', 'ok', 'system', p_detail => format('key-holder:%s: no working key for 90 days', h.id));
      n := n + 1;
    END IF;
  END LOOP;
  RETURN n;
END $$;

------------------------------------------------------------------ Row rules
ALTER TABLE key_holder_passkey ENABLE ROW LEVEL SECURITY;         -- no rule: only the functions reach it
ALTER TABLE api_key_use        ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON api_key     FOR SELECT TO app_admin USING (may_at_sites('update', sites));
CREATE POLICY p_read ON api_key_use FOR SELECT TO app_admin USING (EXISTS (SELECT 1 FROM api_key k WHERE k.id = key_id));
CREATE POLICY p_read ON key_invite  FOR SELECT TO app_admin USING (may_at_sites('update', sites));
CREATE POLICY p_read ON key_holder  FOR SELECT TO app_admin USING (may_everywhere('admin', 'update') OR EXISTS (SELECT 1 FROM api_key k WHERE k.holder_id = key_holder.id));
REVOKE ALL ON key_holder, key_holder_passkey, api_key, api_key_use, key_invite FROM PUBLIC;
GRANT SELECT (id, name, scopes, sites, valid_to, holder_id, reissued_at, old_until, revoked_at, public_ref, created_at, created_by, updated_at, updated_by, row_version)
  ON api_key TO app_admin;                                       -- never the hashes
GRANT SELECT (id, kind, name_enc, email_enc, key_id, company, key_name, scopes, sites, days, holder_id, account_id, expires_at, ended_at, outcome, public_ref, created_at, created_by)
  ON key_invite TO app_admin;
GRANT SELECT (id, name_enc, email_enc, key_id, company, public_ref, created_at) ON key_holder TO app_admin;
GRANT SELECT ON api_key_use TO app_admin;

REVOKE ALL ON FUNCTION may_at_sites(text,bigint[]), inviter_ok(bigint,bigint[]), log_key(text,text,text,bigint[]), my_api_key(bigint), replace_key(api_key,bytea,int),
  add_api_key(text,bytea,text[],bigint[],date), change_api_key(bigint,text,text[],bigint[],date), reissue_api_key(bigint,bytea,int), revoke_api_key(bigint),
  invite_to_key(bytea,bytea,bytea,bytea,smallint,text,text,text[],bigint[],int), my_key_invite(bigint), renew_key_invite(bigint,bytea), withdraw_key_invite(bigint),
  my_key_holder(bigint), invite_to_passkey(bigint,bytea), forget_key_holder(bigint), remove_key_holder(bigint), key_invite_by_link(bytea), take_key(bigint,key_invite,bytea),
  sign_up_for_key(bytea,uuid,bytea,bytea,smallint,bytea,bytea,bigint,bytea), accept_key_invite(bigint,bytea,bytea), key_holder_by_credential(bytea),
  key_passkey_used(bytea,bigint), holder_keys(bigint), holder_key(bigint,bigint), holder_reissue_key(bigint,bigint,bytea,int), holder_stop_old_key(bigint,bigint),
  holder_revoke_key(bigint,bigint), use_api_key(bytea), delete_old_key_holders() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION may_at_sites(text,bigint[]), inviter_ok(bigint,bigint[]), add_api_key(text,bytea,text[],bigint[],date), change_api_key(bigint,text,text[],bigint[],date),
  reissue_api_key(bigint,bytea,int), revoke_api_key(bigint), invite_to_key(bytea,bytea,bytea,bytea,smallint,text,text,text[],bigint[],int), renew_key_invite(bigint,bytea),
  withdraw_key_invite(bigint), invite_to_passkey(bigint,bytea), remove_key_holder(bigint) TO app_admin;
GRANT EXECUTE ON FUNCTION key_invite_by_link(bytea), sign_up_for_key(bytea,uuid,bytea,bytea,smallint,bytea,bytea,bigint,bytea), accept_key_invite(bigint,bytea,bytea),
  key_holder_by_credential(bytea), key_passkey_used(bytea,bigint), holder_keys(bigint), holder_reissue_key(bigint,bigint,bytea,int), holder_stop_old_key(bigint,bigint),
  holder_revoke_key(bigint,bigint) TO app_user;
GRANT EXECUTE ON FUNCTION use_api_key(bytea) TO app_api;
GRANT EXECUTE ON FUNCTION delete_old_key_holders() TO app_sync;
COMMIT;
