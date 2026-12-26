-- Documentation: site_attach.md
-- CENTRAL database: attach a new site server step by step, with checks, its own number and a second admin (PostgreSQL 15+)
-- Run after release_integrity.sql, as the owner of the tables. Every site must have the site_database.sql of the same release.
--
-- The same rules for the demo are in web/sisal_web/site_link.py. The application checks the signature of every message from a site
-- before it calls anything here: PostgreSQL has no function for it.
BEGIN;

ALTER TABLE site_node
  ADD code      varchar(30) UNIQUE CHECK (code ~ '^[a-z0-9][a-z0-9-]{1,29}$'),     -- the server's name, for example west-1
  ADD confirmed bigint      NOT NULL DEFAULT 0,        -- the last version that the site has proved it holds
  ADD seen_at   timestamptz,                           -- the last signed message of any kind
  ADD synced_at timestamptz;                           -- when the site last had exactly what central sent
CREATE UNIQUE INDEX ux_site_node_key ON site_node (public_key) WHERE status <> 'retired';

CREATE TABLE site_attach (
  id          bigint       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  location_id bigint       NOT NULL REFERENCES location(id),
  code        varchar(30)  NOT NULL CHECK (code ~ '^[a-z0-9][a-z0-9-]{1,29}$'),
  code_hash   bytea        NOT NULL UNIQUE CHECK (octet_length(code_hash) = 32),   -- of the one-time code. Never the code itself
  state       varchar(9)   NOT NULL DEFAULT 'waiting'
              CHECK (state IN ('waiting','failed','checked','confirmed','approved','attached','dropped','expired')),
  started_by  bigint       NOT NULL REFERENCES person(id),
  started_at  timestamptz  NOT NULL DEFAULT now(),
  valid_to    timestamptz  NOT NULL DEFAULT now() + interval '1 hour',
  public_key  bytea,                                   -- of the first server that used the code
  address     inet,
  other_used  boolean      NOT NULL DEFAULT false,     -- another server tried the same code
  checks      jsonb        NOT NULL DEFAULT '[]',      -- [{"id": "clock", "status": "pass", ...}]
  checked_at  timestamptz,
  approved_by bigint       REFERENCES person(id),
  approved_at timestamptz,
  site_id     bigint       REFERENCES site_node(id),
  ended_at    timestamptz,
  CHECK (approved_by <> started_by),
  CHECK (state NOT IN ('checked','confirmed','approved','attached') OR public_key IS NOT NULL),
  CHECK (state NOT IN ('approved','attached') OR (approved_by IS NOT NULL AND site_id IS NOT NULL))
);
-- One at a time for a site, and for a name
CREATE UNIQUE INDEX ux_site_attach_place ON site_attach (location_id) WHERE ended_at IS NULL;
CREATE UNIQUE INDEX ux_site_attach_code  ON site_attach (code)        WHERE ended_at IS NULL;

-- For the functions below only: write what happened
CREATE FUNCTION log_attach(a site_attach, p_event text, p_result text, p_who text, p_detail text DEFAULT '') RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT log_security_event('admin', p_event, p_result, p_who, p_ip => COALESCE(host(a.address), ''),
                            p_detail => concat_ws(', ', a.code, NULLIF(p_detail, '')), p_place => a.location_id);
$$;

-- For the functions below only: end those whose time is up. An approved one waits for its server
CREATE FUNCTION expire_attaches() RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE site_attach SET state = 'expired', ended_at = now()
   WHERE ended_at IS NULL AND state <> 'approved' AND valid_to <= now();
$$;

------------------------------------------------------------ The admins
CREATE FUNCTION start_site_attach(p_location bigint, p_code text, p_code_hash bytea) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_sync_right('create'); a site_attach;
BEGIN
  PERFORM expire_attaches();
  IF site_of(p_location) IS DISTINCT FROM p_location THEN RAISE EXCEPTION 'Choose a site'; END IF;
  IF EXISTS (SELECT 1 FROM site_node WHERE location_id = p_location) THEN RAISE EXCEPTION 'The site has a server'; END IF;
  IF EXISTS (SELECT 1 FROM site_node WHERE code = p_code) OR EXISTS (SELECT 1 FROM central_node WHERE code = p_code) THEN
    RAISE EXCEPTION 'Another server has that name'; END IF;
  INSERT INTO site_attach (location_id, code, code_hash, started_by) VALUES (p_location, p_code, p_code_hash, u) RETURNING * INTO a;
  PERFORM log_attach(a, 'attaching a site server started', 'ok', 'person ' || u);
  RETURN a.id;
END $$;

-- The admin who started types the number from the server's own screen: the first ten bytes of the SHA-256 of its public key.
-- False when it is wrong, so that the attempt stays in the log.
CREATE FUNCTION confirm_site_attach(p_id bigint, p_number bytea) RETURNS boolean LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_sync_right('create'); a site_attach;
BEGIN
  PERFORM expire_attaches();
  SELECT * INTO a FROM site_attach WHERE id = p_id AND ended_at IS NULL FOR UPDATE;
  IF a.id IS NULL THEN RAISE EXCEPTION 'There is no such server on its way in'; END IF;
  IF a.started_by <> u THEN RAISE EXCEPTION 'Only the admin who started can type the number'; END IF;
  IF a.state <> 'checked' THEN RAISE EXCEPTION 'The checks must pass first'; END IF;
  IF p_number IS DISTINCT FROM substr(sha256(a.public_key), 1, 10) THEN
    PERFORM log_attach(a, 'wrong number from a site server', 'denied', 'person ' || u);
    RETURN false;
  END IF;
  UPDATE site_attach SET state = 'confirmed', valid_to = now() + interval '24 hours' WHERE id = p_id;
  PERFORM log_attach(a, 'site server confirmed by its number', 'ok', 'person ' || u);
  RETURN true;
END $$;

-- Another admin lets it in. The server can then fetch who may open which door. Returns the number of the site server.
CREATE FUNCTION approve_site_attach(p_id bigint, p_priority int DEFAULT 5) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_sync_right('update'); a site_attach; n bigint;
BEGIN
  PERFORM expire_attaches();
  SELECT * INTO a FROM site_attach WHERE id = p_id AND ended_at IS NULL FOR UPDATE;
  IF a.id IS NULL THEN RAISE EXCEPTION 'There is no such server on its way in'; END IF;
  IF a.state <> 'confirmed' THEN RAISE EXCEPTION 'It is not ready to be approved'; END IF;
  IF a.started_by = u THEN RAISE EXCEPTION 'Another admin must approve the server'; END IF;
  PERFORM pg_advisory_xact_lock(4712);                 -- as in check_site_node(): one new site at a time
  SELECT COALESCE(max(id), 0) + 1 INTO n FROM site_node;
  INSERT INTO site_node (id, location_id, public_key, priority, status, added_by, code)
  VALUES (n, a.location_id, a.public_key, p_priority, 'active', a.started_by, a.code);
  INSERT INTO site_admin_log (site_id, person_id, action, detail) VALUES (n, a.started_by, 'added', a.code), (n, u, 'approved', a.code);
  UPDATE site_attach SET state = 'approved', approved_by = u, approved_at = now(), site_id = n WHERE id = p_id;
  PERFORM request_sync(n, 'full');
  PERFORM log_attach(a, 'site server approved', 'ok', 'person ' || u, 'started by person ' || a.started_by);
  RETURN n;
END $$;

-- Stop before the server is approved. After that, set_site() pauses or retires it.
CREATE FUNCTION drop_site_attach(p_id bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_sync_right('create'); a site_attach;
BEGIN
  SELECT * INTO a FROM site_attach WHERE id = p_id AND ended_at IS NULL FOR UPDATE;
  IF a.id IS NULL THEN RAISE EXCEPTION 'There is no such server on its way in'; END IF;
  IF a.state = 'approved' THEN RAISE EXCEPTION 'The server is approved. Pause or retire the site instead'; END IF;
  UPDATE site_attach SET state = 'dropped', ended_at = now() WHERE id = p_id;
  PERFORM log_attach(a, 'attaching a site server stopped', 'ok', 'person ' || u);
END $$;

---------------------------------------------- The server, through the application
-- The first call. Ties the code to one key. error is empty when it went well; it is returned and not raised, so that what is
-- written about a second server stays.
CREATE FUNCTION site_attach_hello(p_code_hash bytea, p_code text, p_public_key bytea, p_address inet,
  OUT attach_id bigint, OUT site_ref uuid, OUT package jsonb, OUT error text) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a site_attach; t central_term := current_term();
BEGIN
  PERFORM expire_attaches();
  IF t.term IS NULL OR current_setting('sisal.node', true) IS DISTINCT FROM (SELECT code FROM central_node WHERE id = t.node_id AND enabled) THEN
    error := 'This server is not primary'; RETURN; END IF;
  SELECT * INTO a FROM site_attach WHERE code_hash = p_code_hash AND state IN ('waiting','failed','checked') FOR UPDATE;
  IF a.id IS NULL THEN error := 'The code is wrong, or its time is up'; RETURN; END IF;
  IF a.public_key <> p_public_key THEN
    UPDATE site_attach SET other_used = true, state = 'failed' WHERE id = a.id;
    a.address := p_address;
    PERFORM log_attach(a, 'another server used the same code', 'denied', 'site:' || a.code);
    error := 'Another server has already used the code. Start again in SISAL'; RETURN;
  END IF;
  IF a.code IS DISTINCT FROM p_code THEN error := 'The code is for another server'; RETURN; END IF;
  IF EXISTS (SELECT 1 FROM site_node WHERE public_key = p_public_key) THEN
    error := 'This server is already attached to a site'; RETURN; END IF;
  UPDATE site_attach SET public_key = p_public_key, address = p_address WHERE id = a.id;
  attach_id := a.id;
  SELECT public_ref INTO site_ref FROM location WHERE id = a.location_id;
  -- Signed, but without anyone in it: before the approval a server learns nothing
  package := jsonb_build_object('site', site_ref, 'node', current_setting('sisal.node'), 'term', t.term, 'full', true, 'since', 0, 'version', 0,
                                'made_at', extract(epoch FROM clock_timestamp()), 'changes', '[]'::jsonb);
END $$;

-- The result of the checks. The application decides each one from the facts that the server sent (judge() in site_link.py).
CREATE FUNCTION save_site_checks(p_id bigint, p_public_key bytea, p_checks jsonb) RETURNS text LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a site_attach; ok boolean; bad text;
BEGIN
  PERFORM expire_attaches();
  SELECT * INTO a FROM site_attach WHERE id = p_id AND state IN ('waiting','failed','checked') FOR UPDATE;
  IF a.id IS NULL OR a.public_key IS DISTINCT FROM p_public_key THEN RAISE EXCEPTION 'The checks are already done, or it is another server'; END IF;
  SELECT count(*) >= 10 AND bool_and(x ->> 'status' IN ('pass','warn')) AND NOT a.other_used,
         string_agg(x ->> 'id', ', ') FILTER (WHERE x ->> 'status' NOT IN ('pass','warn')) INTO ok, bad FROM jsonb_array_elements(p_checks) x;
  ok := COALESCE(ok, false);
  UPDATE site_attach SET checks = p_checks, checked_at = now(), state = CASE WHEN ok THEN 'checked' ELSE 'failed' END,
         valid_to = CASE WHEN ok THEN now() + interval '24 hours' ELSE valid_to END WHERE id = p_id;
  PERFORM log_attach(a, 'site server checked', CASE WHEN ok THEN 'ok' ELSE 'failed' END, 'site:' || a.code, bad);
  RETURN CASE WHEN ok THEN 'checked' ELSE 'failed' END;
END $$;

-- Every signed message from an approved server passes here first
CREATE FUNCTION site_seen(p_site bigint) RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE site_node SET seen_at = clock_timestamp() WHERE id = p_site;
$$;

-- SHA-256 of what the site should have. site_report() in the site's own database writes the lines the same way.
CREATE FUNCTION site_digest(p_site bigint) RETURNS text LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT encode(sha256(convert_to(COALESCE(string_agg(line, chr(10) ORDER BY line COLLATE "C"), ''), 'UTF8')), 'hex') FROM (
    SELECT CASE WHEN row_data ? 'card'
             THEN concat_ws('|', 'C', source_ref, row_data ->> 'person', floor((row_data ->> 'from')::numeric), floor((row_data ->> 'to')::numeric))
             ELSE concat_ws('|', 'R', source_ref, door_ref, row_data ->> 'person', floor((row_data ->> 'from')::numeric), floor((row_data ->> 'to')::numeric),
                            row_data ->> 'factors', floor((row_data ->> 'offline')::numeric)) END AS line
      FROM site_state WHERE site_id = p_site) x;
$$;

-- What the site has after a package: site_report() from its own database. The first time it is right, the server is attached.
CREATE FUNCTION site_synced(p_site bigint, p_report jsonb) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; a site_attach;
BEGIN
  SELECT * INTO s FROM site_node WHERE id = p_site AND enabled FOR UPDATE;
  IF s.id IS NULL THEN RAISE EXCEPTION 'Unknown or disabled site'; END IF;
  IF (p_report ->> 'version')::bigint IS DISTINCT FROM s.version OR p_report ->> 'digest' IS DISTINCT FROM site_digest(p_site) THEN
    RAISE EXCEPTION 'The site does not have what central sent. Fetch everything again'; END IF;
  IF p_report ->> 'broken' IS NOT NULL THEN RAISE EXCEPTION 'The site log has been shortened or changed: investigate'; END IF;
  IF (p_report ->> 'seq')::bigint > 0 THEN
    PERFORM receive_seal(p_site, (p_report ->> 'seq')::bigint, decode(p_report ->> 'hash', 'hex'));
  ELSIF EXISTS (SELECT 1 FROM site_log_seal WHERE site_id = p_site) OR p_report ->> 'seq' IS NULL THEN
    RAISE EXCEPTION 'The site log has been shortened or changed: investigate';
  END IF;
  UPDATE site_node SET confirmed = version, synced_at = clock_timestamp() WHERE id = p_site;
  UPDATE site_attach SET state = 'attached', ended_at = now() WHERE site_id = p_site AND state = 'approved' RETURNING * INTO a;
  IF a.id IS NOT NULL THEN PERFORM log_attach(a, 'site server attached', 'ok', 'site:' || a.code, 'approved by person ' || a.approved_by); END IF;
END $$;

------------------------------------------------------------------ Row rules
ALTER TABLE site_attach ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON site_attach FROM PUBLIC;
CREATE POLICY p_read ON site_attach FOR SELECT TO app_admin USING (may_everywhere('sync', 'read'));
GRANT SELECT (id, location_id, code, state, started_by, started_at, valid_to, address, other_used, checks, checked_at,
              approved_by, approved_at, site_id, ended_at) ON site_attach TO app_admin;      -- not the key: its number must come from the server

REVOKE ALL ON FUNCTION log_attach(site_attach, text, text, text, text), expire_attaches(), start_site_attach(bigint, text, bytea),
  confirm_site_attach(bigint, bytea), approve_site_attach(bigint, int), drop_site_attach(bigint), site_attach_hello(bytea, text, bytea, inet),
  save_site_checks(bigint, bytea, jsonb), site_seen(bigint), site_digest(bigint), site_synced(bigint, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION start_site_attach(bigint, text, bytea), confirm_site_attach(bigint, bytea), approve_site_attach(bigint, int),
  drop_site_attach(bigint) TO app_admin;
GRANT EXECUTE ON FUNCTION site_attach_hello(bytea, text, bytea, inet), save_site_checks(bigint, bytea, jsonb), site_seen(bigint),
  site_synced(bigint, jsonb) TO app_sync;
-- The way around the checks is closed: add_site() took any key
REVOKE ALL ON FUNCTION add_site(bigint, bigint, bytea, int) FROM app_admin, app_user;
COMMIT;
