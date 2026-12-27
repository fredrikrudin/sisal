-- Documentation: site_admin.md
-- SITE database: the site's own admin site: who may sign in, what they may stop, and a log of what they did (PostgreSQL 13+)
-- Run after site_database.sql and site_offline_local.sql in every site's own database, as the owner of the tables. The other side is site_staff.sql.
--
-- Everything here takes access away or gives back what was taken away here. Nothing can open a door that central did not allow.
BEGIN;

------------------------------------------------------------- From central, replaced by every package
CREATE TABLE local_door (door_ref uuid PRIMARY KEY, name varchar(100) NOT NULL, place varchar(100) NOT NULL);
CREATE TABLE local_card_no (card_ref uuid PRIMARY KEY, card_no varchar(20) NOT NULL, qr_ref varchar(24) NOT NULL);
CREATE TABLE staff (
  staff_ref  uuid         PRIMARY KEY,
  person_ref uuid         NOT NULL,
  username   varchar(100) NOT NULL,
  role       varchar(6)   NOT NULL CHECK (role IN ('admin','issuer')),
  valid_to   timestamptz  NOT NULL
);

------------------------------------------------------------- Made here, and never sent anywhere
-- A passkey belongs to one host name, so the one for central does not work here. It ends with the right to work here.
CREATE TABLE staff_passkey (
  credential_id bytea        PRIMARY KEY,
  staff_ref     uuid         NOT NULL UNIQUE REFERENCES staff ON DELETE CASCADE,       -- one each; a new one replaces it
  public_key    bytea        NOT NULL,
  sign_count    bigint       NOT NULL,
  name          varchar(60)  NOT NULL,
  added_at      timestamptz  NOT NULL DEFAULT now(),
  last_used     timestamptz
);
CREATE TABLE staff_code (                            -- one-time code to register a passkey, given after an ID check
  staff_ref uuid         PRIMARY KEY REFERENCES staff ON DELETE CASCADE,
  code_hash bytea        NOT NULL,
  valid_to  timestamptz  NOT NULL DEFAULT now() + interval '30 minutes',
  tries     smallint     NOT NULL DEFAULT 0,
  used_at   timestamptz                              -- set when the code is typed; the row goes when the passkey is saved
);

------------------------------------------------------------- What staff did. Chained as site_event
CREATE TABLE staff_event (
  seq       bigint       PRIMARY KEY,
  event_at  timestamptz  NOT NULL,
  who       varchar(100) NOT NULL,                   -- username, 'server' for the command on the server, '-' for unknown
  what      varchar(100) NOT NULL,
  detail    varchar(500) NOT NULL,
  prev_hash bytea        NOT NULL,
  hash      bytea        NOT NULL
);
CREATE FUNCTION staff_event_hash(e staff_event) RETURNS bytea LANGUAGE sql IMMUTABLE AS $$
  SELECT sha256(e.prev_hash || convert_to(concat_ws(U&'\001F', e.seq, extract(epoch FROM e.event_at), e.who, e.what, e.detail), 'UTF8'));
$$;
CREATE TRIGGER trg_protect     BEFORE UPDATE OR DELETE ON staff_event FOR EACH ROW       EXECUTE FUNCTION protect_event();
CREATE TRIGGER trg_no_truncate BEFORE TRUNCATE         ON staff_event FOR EACH STATEMENT EXECUTE FUNCTION protect_event();

CREATE FUNCTION add_staff_event(p_who text, p_what text, p_detail text DEFAULT '') RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE l staff_event; e staff_event;
BEGIN
  PERFORM pg_advisory_xact_lock(4712);
  SELECT * INTO l FROM staff_event ORDER BY seq DESC LIMIT 1;
  e.seq := COALESCE(l.seq, 0) + 1;  e.event_at := clock_timestamp();
  -- Control characters become spaces, so that nobody can forge a line or a separator
  e.who := left(regexp_replace(p_who, '[[:cntrl:]]', ' ', 'g'), 100);
  e.what := left(regexp_replace(p_what, '[[:cntrl:]]', ' ', 'g'), 100);
  e.detail := left(regexp_replace(COALESCE(p_detail, ''), '[[:cntrl:]]', ' ', 'g'), 500);
  e.prev_hash := COALESCE(l.hash, '\x00');  e.hash := staff_event_hash(e);
  INSERT INTO staff_event VALUES (e.*);
END $$;

-- First faulty event, or empty if the log is unbroken. As first_broken_event() for the doors
CREATE FUNCTION first_broken_staff_event() RETURNS bigint LANGUAGE sql STABLE AS $$
  SELECT min(seq) FROM (SELECT e.seq, e.hash = staff_event_hash(e) AS ok,
      e.prev_hash = COALESCE(lag(e.hash) OVER (ORDER BY e.seq), '\x00') AS linked,
      e.seq = row_number() OVER (ORDER BY e.seq) AS complete FROM staff_event e) x
   WHERE NOT (ok AND linked AND complete);
$$;

------------------------------------------------------------- Who may do what
-- Right now: the right has not ended, and the person is not stopped at this site.
CREATE VIEW staff_now AS
  SELECT s.* FROM staff s WHERE clock_timestamp() < s.valid_to
     AND NOT EXISTS (SELECT 1 FROM local_block b WHERE b.person_ref = s.person_ref);

CREATE FUNCTION need_staff(p_by uuid, p_admin boolean) RETURNS staff LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff;
BEGIN
  SELECT * INTO s FROM staff_now WHERE staff_ref = p_by;
  IF s.staff_ref IS NULL THEN RAISE EXCEPTION 'You no longer work at this site'; END IF;
  IF p_admin AND s.role <> 'admin' THEN RAISE EXCEPTION 'Only an admin can do that'; END IF;
  RETURN s;
END $$;

-- Whose card it is. Also answers for a card that central has since ended, from the log of the doors
CREATE FUNCTION card_person(p_card uuid) RETURNS uuid LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((SELECT person_ref FROM local_card WHERE card_ref = p_card),
                  (SELECT person_ref FROM site_event WHERE card_ref = p_card AND person_ref IS NOT NULL ORDER BY seq DESC LIMIT 1));
$$;
CREATE FUNCTION need_reason(p_reason text) RETURNS text LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
  IF length(trim(COALESCE(p_reason, ''))) NOT BETWEEN 5 AND 200 THEN RAISE EXCEPTION 'Give a reason, 5 to 200 characters'; END IF;
  RETURN trim(p_reason);
END $$;
CREATE FUNCTION card_name(p_card uuid) RETURNS text LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((SELECT card_no FROM local_card_no WHERE card_ref = p_card), p_card::text);
$$;

------------------------------------------------------------- Stops at this site
-- Issuers and admins stop a card. It counts at the next door, and no sync removes it.
CREATE FUNCTION stop_card(p_by uuid, p_card uuid, p_reason text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_staff(p_by, false); r text := need_reason(p_reason);
BEGIN
  IF NOT EXISTS (SELECT 1 FROM local_card WHERE card_ref = p_card) THEN RAISE EXCEPTION 'No such card in use here'; END IF;
  IF card_person(p_card) = s.person_ref THEN RAISE EXCEPTION 'You cannot stop your own card. Ask a colleague'; END IF;
  INSERT INTO local_card_block (card_ref, reason, made_by) VALUES (p_card, r, s.username) ON CONFLICT DO NOTHING;
  IF NOT FOUND THEN RAISE EXCEPTION 'The card is already stopped here'; END IF;
  PERFORM add_staff_event(s.username, 'card stopped', card_name(p_card) || ': ' || r);
END $$;

-- Only what was stopped here. A card or a person that central stopped is not in these tables, and stays stopped.
CREATE FUNCTION lift_card_stop(p_by uuid, p_card uuid, p_reason text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_staff(p_by, true); r text := need_reason(p_reason);
BEGIN
  IF card_person(p_card) = s.person_ref THEN RAISE EXCEPTION 'You cannot start your own card again. Ask a colleague'; END IF;
  DELETE FROM local_card_block WHERE card_ref = p_card;
  IF NOT FOUND THEN RAISE EXCEPTION 'The card is not stopped here'; END IF;
  PERFORM add_staff_event(s.username, 'card stop lifted', card_name(p_card) || ': ' || r);
END $$;

-- Every card the person has, at every door here. The person is pointed out by one of their cards, since the site has no names.
CREATE FUNCTION stop_person(p_by uuid, p_card uuid, p_reason text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_staff(p_by, true); r text := need_reason(p_reason); p uuid := card_person(p_card);
BEGIN
  IF p IS NULL THEN RAISE EXCEPTION 'No such card in use here'; END IF;
  IF p = s.person_ref THEN RAISE EXCEPTION 'You cannot stop yourself'; END IF;
  INSERT INTO local_block (person_ref, reason, made_by) VALUES (p, r, s.username) ON CONFLICT DO NOTHING;
  IF NOT FOUND THEN RAISE EXCEPTION 'The person is already stopped here'; END IF;
  PERFORM add_staff_event(s.username, 'person stopped', 'holder of ' || card_name(p_card) || ': ' || r);
END $$;

CREATE FUNCTION lift_person_stop(p_by uuid, p_person uuid, p_reason text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_staff(p_by, true); r text := need_reason(p_reason);
BEGIN
  DELETE FROM local_block WHERE person_ref = p_person;
  IF NOT FOUND THEN RAISE EXCEPTION 'The person is not stopped here'; END IF;
  PERFORM add_staff_event(s.username, 'person stop lifted', COALESCE('holder of ' || (SELECT string_agg(card_name(card_ref), ', ')
                            FROM local_card WHERE person_ref = p_person), p_person::text) || ': ' || r);
END $$;

-- The site program looks at sync_wanted every second, and is the only one that calls central
CREATE FUNCTION ask_sync(p_by uuid) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_staff(p_by, false);
BEGIN
  UPDATE site_link SET sync_wanted = clock_timestamp();
  IF NOT FOUND THEN RAISE EXCEPTION 'This server is not attached to central yet'; END IF;
  PERFORM add_staff_event(s.username, 'sync asked for');
END $$;

------------------------------------------------------------- Signing in
-- A code from an admin here, to someone else, after checking an ID document in person
CREATE FUNCTION add_staff_code(p_by uuid, p_staff uuid, p_hash bytea, p_id_check text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_staff(p_by, true); t staff;
BEGIN
  IF (p_id_check IN ('passport','national_id','driving_licence')) IS NOT TRUE THEN RAISE EXCEPTION 'Choose the ID document you checked'; END IF;
  SELECT * INTO t FROM staff_now WHERE staff_ref = p_staff;
  IF t.staff_ref IS NULL THEN RAISE EXCEPTION 'That person does not work at this site'; END IF;
  IF t.person_ref = s.person_ref THEN RAISE EXCEPTION 'Nobody can issue a code for themselves'; END IF;
  INSERT INTO staff_code (staff_ref, code_hash) VALUES (p_staff, p_hash)
  ON CONFLICT (staff_ref) DO UPDATE SET code_hash = EXCLUDED.code_hash, valid_to = EXCLUDED.valid_to, tries = 0, used_at = NULL;
  PERFORM add_staff_event(s.username, 'code for a passkey issued', t.username || ', ID checked: ' || p_id_check);
END $$;

-- For the very first one, and when no admin here can sign in: from the command on the server. Only for the owner of the tables
CREATE FUNCTION add_server_code(p_username text, p_hash bytea) RETURNS void LANGUAGE plpgsql AS $$
DECLARE t staff;
BEGIN
  SELECT * INTO t FROM staff_now WHERE username = p_username;
  IF t.staff_ref IS NULL THEN RAISE EXCEPTION 'Nobody with that username works at this site'; END IF;
  INSERT INTO staff_code (staff_ref, code_hash) VALUES (t.staff_ref, p_hash)
  ON CONFLICT (staff_ref) DO UPDATE SET code_hash = EXCLUDED.code_hash, valid_to = EXCLUDED.valid_to, tries = 0, used_at = NULL;
  PERFORM add_staff_event('server', 'code for a passkey issued', t.username);
END $$;

-- The account the code belongs to, or empty. Works once, and five wrong tries end it. Answers instead of raising an error, or
-- the count would be undone with the transaction.
CREATE FUNCTION use_staff_code(p_username text, p_hash bytea) RETURNS uuid LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c staff_code;
BEGIN
  SELECT k.* INTO c FROM staff_code k JOIN staff_now s USING (staff_ref)
   WHERE s.username = p_username AND k.used_at IS NULL AND clock_timestamp() < k.valid_to AND k.tries < 5 FOR UPDATE OF k;
  IF c.staff_ref IS NULL THEN RETURN NULL; END IF;
  IF c.code_hash <> p_hash THEN
    UPDATE staff_code SET tries = tries + 1 WHERE staff_ref = c.staff_ref;
    IF c.tries = 4 THEN PERFORM add_staff_event(p_username, 'code for a passkey ended', 'five wrong tries'); END IF;
    RETURN NULL;
  END IF;
  UPDATE staff_code SET used_at = clock_timestamp() WHERE staff_ref = c.staff_ref;
  RETURN c.staff_ref;
END $$;

-- Only after a code, within 15 minutes, and it replaces the older passkey
CREATE FUNCTION save_passkey(p_staff uuid, p_credential bytea, p_public_key bytea, p_count bigint, p_name text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_staff(p_staff, false);
BEGIN
  DELETE FROM staff_code WHERE staff_ref = p_staff AND used_at > clock_timestamp() - interval '15 minutes';
  IF NOT FOUND THEN RAISE EXCEPTION 'Start again with a new code'; END IF;
  DELETE FROM staff_passkey WHERE staff_ref = p_staff;
  INSERT INTO staff_passkey (credential_id, staff_ref, public_key, sign_count, name) VALUES (p_credential, p_staff, p_public_key, p_count, p_name);
  PERFORM add_staff_event(s.username, 'passkey registered', p_name);
END $$;

-- After the signature is checked. False when the counter did not go up, which may mean that the key was copied.
CREATE FUNCTION use_passkey(p_credential bytea, p_count bigint) RETURNS boolean LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  UPDATE staff_passkey SET sign_count = p_count, last_used = clock_timestamp()
   WHERE credential_id = p_credential AND (sign_count = 0 OR p_count > sign_count);
  RETURN FOUND;
END $$;

------------------------------------------------------------- From the package
-- apply_package() as before, and in the same transaction the lists from site_staff.sql. A package without them changes nothing
-- here, so a central server that has not been updated yet does not lock everybody out.
ALTER FUNCTION apply_package(jsonb) RENAME TO apply_rights;
CREATE FUNCTION apply_package(p jsonb) RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE v bigint := apply_rights(p); a jsonb := p->'site_admin';
BEGIN
  IF jsonb_typeof(a) IS DISTINCT FROM 'object' THEN RETURN v; END IF;
  DELETE FROM local_door;
  INSERT INTO local_door SELECT (x->>'ref')::uuid, x->>'name', x->>'place' FROM jsonb_array_elements(a->'doors') x;
  DELETE FROM local_card_no n WHERE NOT EXISTS (SELECT 1 FROM local_card_block b WHERE b.card_ref = n.card_ref);     -- a stop keeps its number
  INSERT INTO local_card_no SELECT (x->>'ref')::uuid, x->>'card_no', x->>'qr_ref' FROM jsonb_array_elements(a->'cards') x ON CONFLICT DO NOTHING;
  DELETE FROM staff WHERE staff_ref NOT IN (SELECT (x->>'ref')::uuid FROM jsonb_array_elements(a->'staff') x);       -- and their passkeys
  INSERT INTO staff SELECT (x->>'ref')::uuid, (x->>'person')::uuid, x->>'username', x->>'role', to_timestamp((x->>'to')::numeric)
    FROM jsonb_array_elements(a->'staff') x
  ON CONFLICT (staff_ref) DO UPDATE SET person_ref = EXCLUDED.person_ref, username = EXCLUDED.username, role = EXCLUDED.role, valid_to = EXCLUDED.valid_to;
  RETURN v;
END $$;

------------------------------------------------------------- The login of the web server
-- It reads, and calls the functions above. It owns nothing, writes to no table, and cannot apply a package or make a server code.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'site_web') THEN CREATE ROLE site_web NOLOGIN; END IF;
END $$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
GRANT SELECT ON site_config, local_right, local_card, local_card_block, local_block, site_event, local_door, local_card_no,
  staff_now, staff_passkey, staff_event, site_contact, site_link TO site_web;
GRANT EXECUTE ON FUNCTION event_hash(site_event), first_broken_event(), staff_event_hash(staff_event), first_broken_staff_event(),
  site_connection(), ask_sync(uuid), add_staff_event(text, text, text), stop_card(uuid, uuid, text), lift_card_stop(uuid, uuid, text), stop_person(uuid, uuid, text),
  lift_person_stop(uuid, uuid, text), add_staff_code(uuid, uuid, bytea, text), use_staff_code(text, bytea),
  save_passkey(uuid, bytea, bytea, bigint, text), use_passkey(bytea, bigint) TO site_web;
COMMIT;
