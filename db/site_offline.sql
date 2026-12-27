-- Documentation: site_offline.md
-- CENTRAL database: sites that cannot be reached: their state, alarms, stopped cards they do not know about, and coming back (PostgreSQL 15+)
-- Run after site_attach.sql, as the owner of the tables. Every site must have site_offline_local.sql.
--
-- The same rules for the demo are in web/sisal_web/site_offline.py.
BEGIN;

ALTER TABLE site_node
  ADD back_at        timestamptz,                    -- when it came back after an interruption
  ADD away           boolean      NOT NULL DEFAULT false,      -- gone for more than 30 days. Paused until an admin lets it in
  ADD announced      varchar(12)  NOT NULL DEFAULT 'online',   -- the state that the security log was last told about
  ADD planned_until  timestamptz,
  ADD planned_reason varchar(200),
  ADD planned_by     bigint       REFERENCES person(id),
  ADD CHECK (planned_until IS NULL OR (planned_reason IS NOT NULL AND planned_by IS NOT NULL));

-- A stopped card that a site without contact still lets in. Rows go when the site is up to date again; what happened is in the security log.
CREATE TABLE site_card_warning (
  site_id   bigint      NOT NULL REFERENCES site_node(id),
  card_ref  uuid        NOT NULL,
  warned_at timestamptz,                             -- when the security log was told
  told_by   bigint      REFERENCES person(id),       -- who noted that the guard has stopped it there
  told_at   timestamptz,
  PRIMARY KEY (site_id, card_ref),
  CHECK ((told_by IS NULL) = (told_at IS NULL))
);
-- What the guards have stopped at each site, as the site last said. Only shown: central decides nothing from it.
CREATE TABLE site_stop (
  site_id    bigint       NOT NULL REFERENCES site_node(id),
  kind       varchar(6)   NOT NULL CHECK (kind IN ('card','person')),
  ref        uuid         NOT NULL,
  reason     varchar(200) NOT NULL DEFAULT '',
  made_by    varchar(60)  NOT NULL DEFAULT '',       -- a user name at the site
  stopped_at timestamptz,
  PRIMARY KEY (site_id, kind, ref)
);

----------------------------------------------------------------- The state
-- Worked out when somebody asks, so it is never old. The limits are the same as in site_connection() at the site.
-- p_from: count silence from here at the earliest, for a central server that has itself been down.
CREATE FUNCTION site_contact_state(p_site bigint, p_from timestamptz DEFAULT NULL) RETURNS text LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN s.away THEN 'away'
              WHEN s.status <> 'active' THEN s.status
              WHEN s.synced_at IS NULL THEN 'first sync'
              WHEN q.quiet > interval '4 hours'    THEN 'down'
              WHEN q.quiet > interval '15 minutes' THEN 'offline'
              WHEN q.quiet > interval '5 minutes'  THEN 'late'
              WHEN clock_timestamp() - GREATEST(s.synced_at, p_from) > interval '5 minutes' THEN
                CASE WHEN clock_timestamp() - s.back_at <= interval '5 minutes' THEN 'catching up' ELSE 'failing' END
              ELSE 'online' END
    FROM site_node s CROSS JOIN LATERAL (SELECT clock_timestamp() - GREATEST(s.seen_at, p_from) AS quiet) q WHERE s.id = p_site;
$$;

-- As in site_attach.sql, and it also notes a site that comes back. One that was gone for more than 30 days is paused.
CREATE OR REPLACE FUNCTION site_seen(p_site bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; t timestamptz := clock_timestamp();
BEGIN
  SELECT * INTO s FROM site_node WHERE id = p_site FOR UPDATE;
  IF s.status = 'active' AND t - s.seen_at > interval '30 days' THEN
    UPDATE site_node SET seen_at = t, status = 'paused', away = true WHERE id = p_site;
    PERFORM log_security_event('system', 'a site server came back after a long time', 'denied', 'site:' || COALESCE(s.code, s.id::text),
      p_detail => format('%s days. It gets nothing until an admin lets it in', extract(day FROM t - s.seen_at)), p_place => s.location_id);
  ELSE
    UPDATE site_node SET seen_at = t, back_at = CASE WHEN t - s.seen_at > interval '5 minutes' THEN t ELSE back_at END WHERE id = p_site;
  END IF;
END $$;

-- A site that is up to date: nothing is uncertain any more, and what waited for it is done.
CREATE FUNCTION site_up_to_date() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  DELETE FROM site_card_warning WHERE site_id = NEW.id;
  UPDATE sync_job SET started_at = COALESCE(started_at, NEW.synced_at), done_at = NEW.synced_at
   WHERE site_id = NEW.id AND done_at IS NULL AND requested_at <= NEW.fetched_at;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_up_to_date AFTER UPDATE OF synced_at ON site_node FOR EACH ROW
  WHEN (NEW.synced_at IS NOT NULL) EXECUTE FUNCTION site_up_to_date();

-- As in sync_roles_and_priorities.sql, but a job for a site without contact waits in its place, so that a lost site never
-- stands first in the queue and holds up the others. It is handed out as soon as the site calls.
CREATE OR REPLACE FUNCTION next_sync_job() RETURNS TABLE (job_id bigint, site_id bigint, kind text) LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE sync_job j SET started_at = clock_timestamp(), attempts = j.attempts + 1
   WHERE j.id = (SELECT q.id FROM sync_job q JOIN sync_kind k ON k.code = q.kind
                   JOIN site_node s ON s.id = q.site_id AND s.enabled
                  WHERE q.done_at IS NULL
                    AND (s.seen_at IS NULL OR s.seen_at > clock_timestamp() - interval '5 minutes')
                    AND (q.started_at IS NULL OR q.started_at < clock_timestamp() - interval '2 minutes')
                  ORDER BY (k.send_order = 1) DESC,
                           (clock_timestamp() - q.requested_at > k.max_wait) DESC,
                           k.send_order, s.priority, q.requested_at, q.id
                  LIMIT 1 FOR UPDATE OF q SKIP LOCKED)
  RETURNING j.id, j.site_id, j.kind::text;
$$;

---------------------------------- Stopped cards that a site does not know about
-- Every row that the site can have: what it has proved, and everything prepared since, in case it was cut off before it could answer.
CREATE FUNCTION site_may_have(p_site bigint) RETURNS TABLE (source_ref uuid, door_ref uuid, row_data jsonb) LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT x.source_ref, x.door_ref, x.row_data
    FROM (SELECT DISTINCT ON (c.source_ref, c.door_ref) c.source_ref, c.door_ref, c.row_data
            FROM site_change c JOIN site_node s ON s.id = c.site_id AND c.version <= s.confirmed
           WHERE c.site_id = p_site ORDER BY c.source_ref, c.door_ref, c.version DESC) x
   WHERE x.row_data IS NOT NULL
  UNION ALL
  SELECT c.source_ref, c.door_ref, c.row_data FROM site_change c JOIN site_node s ON s.id = c.site_id AND c.version > s.confirmed
   WHERE c.site_id = p_site AND c.row_data IS NOT NULL;
$$;

-- Cards that should no longer open a door at the site, but do so until the site is told or its offline limit is reached.
-- Counts from the latest package that was made for the site, so the time is never too short.
CREATE FUNCTION site_open_cards(p_site bigint) RETURNS TABLE (card_ref uuid, doors uuid[], open_until timestamptz) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node;
BEGIN
  SELECT * INTO s FROM site_node WHERE id = p_site;
  IF s.id IS NULL OR s.synced_at IS NULL OR s.status = 'retired' THEN RETURN; END IF;
  IF s.enabled THEN PERFORM prepare_site(p_site); END IF;          -- so that site_state is what the site should have now
  RETURN QUERY
  WITH had AS MATERIALIZED (SELECT * FROM site_may_have(p_site)),
  pair AS (
    SELECT c.source_ref AS card, r.door_ref AS door,
           LEAST(to_timestamp((c.row_data ->> 'to')::numeric), to_timestamp((r.row_data ->> 'to')::numeric),
                 GREATEST(s.fetched_at, s.synced_at) + make_interval(secs => (r.row_data ->> 'offline')::float8)) AS until_at
      FROM had c JOIN had r ON r.row_data ->> 'person' = c.row_data ->> 'person' AND NOT r.row_data ? 'card'
     WHERE c.row_data ? 'card')
  SELECT p.card, array_agg(DISTINCT p.door), max(p.until_at) FROM pair p
   WHERE p.until_at > clock_timestamp()
     AND CASE WHEN s.enabled
           THEN NOT EXISTS (SELECT 1 FROM site_state c JOIN site_state r ON r.site_id = c.site_id AND r.row_data ->> 'person' = c.row_data ->> 'person'
                             WHERE c.site_id = p_site AND c.source_ref = p.card AND c.row_data ? 'card' AND r.door_ref = p.door AND NOT r.row_data ? 'card')
           ELSE NOT EXISTS (SELECT 1 FROM credential k JOIN issued_card i ON i.credential_id = k.id      -- a paused site gets nothing prepared
                             WHERE k.public_ref = p.card AND k.status = 1 AND i.status = 'active'
                               AND NOT EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = i.person_id AND b.lifted_at IS NULL)) END
   GROUP BY p.card;
END $$;

-- For whoever stops a card or blocks a person: where the person's cards still open doors. Empty when every site is in contact.
CREATE FUNCTION open_elsewhere(p_person bigint) RETURNS TABLE (site bigint, card bigint, doors uuid[], open_until timestamptz, told_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF p_person = me() OR NOT may_person('card', 'read', p_person) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  RETURN QUERY
  SELECT s.location_id, i.id, o.doors, o.open_until, w.told_at
    FROM site_node s CROSS JOIN LATERAL site_open_cards(s.id) o
    JOIN credential k ON k.public_ref = o.card_ref JOIN issued_card i ON i.credential_id = k.id AND i.person_id = p_person
    LEFT JOIN site_card_warning w ON w.site_id = s.id AND w.card_ref = o.card_ref
   WHERE site_contact_state(s.id) NOT IN ('online','catching up');
END $$;

-- Note that somebody at the site has stopped the card there. It is the word of whoever called; the site confirms it when it is back.
CREATE FUNCTION tell_site(p_location bigint, p_card bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; c uuid; p bigint;
BEGIN
  SELECT * INTO s FROM site_node WHERE location_id = p_location AND status <> 'retired';
  SELECT k.public_ref, i.person_id INTO c, p FROM issued_card i JOIN credential k ON k.id = i.credential_id WHERE i.id = p_card;
  IF me() IS NULL OR p IS NULL OR p = me() OR NOT (may_person('card', 'update', p) OR may_at('card', 'update', p_location)) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF s.id IS NULL OR NOT EXISTS (SELECT 1 FROM site_open_cards(s.id) o WHERE o.card_ref = c) THEN
    RAISE EXCEPTION 'The card does not open anything there'; END IF;
  INSERT INTO site_card_warning AS w (site_id, card_ref, told_by, told_at) VALUES (s.id, c, me(), now())
  ON CONFLICT (site_id, card_ref) DO UPDATE SET told_by = EXCLUDED.told_by, told_at = EXCLUDED.told_at;
  PERFORM log_security_event('change', 'noted that a card was stopped at the site', 'ok', 'person ' || me(), p_detail => 'card ' || p_card, p_place => p_location);
END $$;

-- The whole list from local_stops() at the site, each time it is up to date. The application has checked the signature.
CREATE FUNCTION save_site_stops(p_site bigint, p_stops jsonb) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; x record;
BEGIN
  SELECT * INTO s FROM site_node WHERE id = p_site AND enabled FOR UPDATE;
  IF s.id IS NULL THEN RAISE EXCEPTION 'Unknown or disabled site'; END IF;
  IF jsonb_typeof(p_stops) IS DISTINCT FROM 'array' OR jsonb_array_length(p_stops) > 200 THEN RAISE EXCEPTION 'Not a list of stops'; END IF;
  FOR x IN
    WITH new AS MATERIALIZED (
      SELECT DISTINCT ON (e ->> 'kind', e ->> 'ref') e ->> 'kind' AS kind, (e ->> 'ref')::uuid AS ref, left(COALESCE(e ->> 'reason', ''), 200) AS reason,
             left(COALESCE(e ->> 'by', ''), 60) AS made_by, (e ->> 'at')::timestamptz AS at FROM jsonb_array_elements(p_stops) e),
    gone AS (DELETE FROM site_stop o WHERE o.site_id = p_site AND NOT EXISTS (SELECT 1 FROM new n WHERE (n.kind, n.ref) = (o.kind, o.ref)) RETURNING o.kind, o.ref),
    come AS (INSERT INTO site_stop SELECT p_site, n.kind, n.ref, n.reason, n.made_by, n.at FROM new n ON CONFLICT DO NOTHING RETURNING kind, ref)
    SELECT kind, ref, ' stopped at the site' AS what FROM come UNION ALL SELECT kind, ref, ' stop at the site lifted' FROM gone
  LOOP
    PERFORM log_security_event('change', x.kind || x.what, 'ok', 'site:' || COALESCE(s.code, s.id::text), p_detail => x.kind || ' ' || x.ref, p_place => s.location_id);
  END LOOP;
END $$;

------------------------------------------------------------ The admins
-- Let a server that was away for more than 30 days in again. It gets everything anew.
CREATE FUNCTION let_site_in(p_site bigint, p_reason text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_sync_right('update'); s site_node;
BEGIN
  IF length(trim(COALESCE(p_reason, ''))) < 5 THEN RAISE EXCEPTION 'Say briefly how you know that it is the right server'; END IF;
  SELECT * INTO s FROM site_node WHERE id = p_site AND away FOR UPDATE;
  IF s.id IS NULL THEN RAISE EXCEPTION 'The server does not wait to be let in'; END IF;
  PERFORM set_site(p_site, 'active', s.priority, left(p_reason, 200));
END $$;
-- However it is started or retired, it is not away any more
CREATE FUNCTION end_away() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NEW.status <> 'paused' AND OLD.away THEN
    NEW.away := false;  NEW.back_at := clock_timestamp();
    PERFORM log_security_event('admin', CASE NEW.status WHEN 'active' THEN 'site server let in again' ELSE 'site server retired' END, 'ok', COALESCE('person ' || me(), 'system'),
                               p_detail => COALESCE(NEW.code, NEW.id::text), p_place => NEW.location_id);
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_away BEFORE UPDATE OF status ON site_node FOR EACH ROW EXECUTE FUNCTION end_away();

-- Say that a site will be without contact, for example while its server is moved. Only the alarm about the site is quiet:
-- the doors, their limits and the warnings about stopped cards are as always. 0 hours ends it.
CREATE FUNCTION plan_site_outage(p_location bigint, p_hours int, p_reason text DEFAULT '') RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF me() IS NULL OR NOT may_at('sync', 'update', p_location) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF p_hours IS NULL OR p_hours NOT BETWEEN 0 AND 72 THEN RAISE EXCEPTION 'A planned outage lasts 1 to 72 hours'; END IF;
  IF p_hours > 0 AND length(trim(COALESCE(p_reason, ''))) < 5 THEN RAISE EXCEPTION 'Say briefly why the site will be without contact'; END IF;
  UPDATE site_node SET planned_until = CASE WHEN p_hours > 0 THEN now() + make_interval(hours => p_hours) END,
         planned_reason = CASE WHEN p_hours > 0 THEN left(trim(p_reason), 200) END, planned_by = CASE WHEN p_hours > 0 THEN me() END
   WHERE location_id = p_location AND status <> 'retired';
  IF NOT FOUND THEN RAISE EXCEPTION 'The site has no server'; END IF;
  PERFORM log_security_event('admin', CASE WHEN p_hours > 0 THEN 'planned outage' ELSE 'planned outage ended' END, 'ok', 'person ' || me(),
                             p_detail => CASE WHEN p_hours > 0 THEN format('%s hours: %s', p_hours, trim(p_reason)) ELSE '' END, p_place => p_location);
END $$;

-- For the page: the servers at the admin's sites. Without their keys.
CREATE FUNCTION site_servers() RETURNS TABLE (site_id bigint, location_id bigint, code text, state text, seen_at timestamptz, synced_at timestamptz,
  packaged_at timestamptz, planned_until timestamptz, planned_reason text) LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT s.id, s.location_id, s.code::text, site_contact_state(s.id), s.seen_at, s.synced_at, GREATEST(s.fetched_at, s.synced_at),
         CASE WHEN s.planned_until > now() THEN s.planned_until END, CASE WHEN s.planned_until > now() THEN s.planned_reason::text END
    FROM site_node s WHERE s.status <> 'retired' AND may_at('sync', 'read', s.location_id);
$$;

------------------------------------------------------------ The watch
-- Every minute, by the application. Puts each thing in the security log once: a site that is lost or back, and a stopped card
-- that can still open doors. p_from: when the application started. Returns how many entries it made.
CREATE FUNCTION watch_sites(p_from timestamptz DEFAULT NULL) RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; st text; o record; n int := 0;
BEGIN
  FOR s IN SELECT * FROM site_node WHERE synced_at IS NOT NULL AND status <> 'retired' ORDER BY id FOR UPDATE LOOP
    st := site_contact_state(s.id, p_from);
    IF st IN ('offline','down','failing','away') AND st <> s.announced AND (s.planned_until > now()) IS NOT TRUE THEN
      PERFORM log_security_event('system', 'a site is ' || st, 'failed', 'system',
        p_detail => format('%s, last contact %s UTC', s.code, to_char(s.seen_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI')), p_place => s.location_id);
      UPDATE site_node SET announced = st WHERE id = s.id;  n := n + 1;
    ELSIF st = 'online' AND s.announced <> 'online' THEN
      PERFORM log_security_event('system', 'a site is back', 'ok', 'system', p_detail => COALESCE(s.code, ''), p_place => s.location_id);
      UPDATE site_node SET announced = 'online' WHERE id = s.id;  n := n + 1;
    END IF;
    IF site_contact_state(s.id) NOT IN ('online','catching up') THEN
      FOR o IN SELECT c.*, i.id AS card FROM site_open_cards(s.id) c LEFT JOIN credential k ON k.public_ref = c.card_ref LEFT JOIN issued_card i ON i.credential_id = k.id
                WHERE NOT EXISTS (SELECT 1 FROM site_card_warning w WHERE w.site_id = s.id AND w.card_ref = c.card_ref AND w.warned_at IS NOT NULL) LOOP
        INSERT INTO site_card_warning AS w (site_id, card_ref, warned_at) VALUES (s.id, o.card_ref, now())
        ON CONFLICT (site_id, card_ref) DO UPDATE SET warned_at = now();
        PERFORM log_security_event('system', 'a stopped card can still open doors', 'failed', 'system', p_detail => format('%s has no contact. Card %s, %s doors, until %s UTC at the latest',
          s.code, COALESCE(o.card::text, 'deleted'), cardinality(o.doors), to_char(o.open_until AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI')), p_place => s.location_id);
        n := n + 1;
      END LOOP;
    END IF;
  END LOOP;
  RETURN n;
END $$;

------------------------------------------------------------------ Row rules
ALTER TABLE site_card_warning ENABLE ROW LEVEL SECURITY;
ALTER TABLE site_stop ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON site_card_warning, site_stop FROM PUBLIC;
CREATE FUNCTION site_place(p_site bigint) RETURNS bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$ SELECT location_id FROM site_node WHERE id = p_site; $$;
CREATE POLICY p_read ON site_card_warning FOR SELECT TO app_admin USING (may_at('sync', 'read', site_place(site_id)));
CREATE POLICY p_read ON site_stop         FOR SELECT TO app_admin USING (may_at('sync', 'read', site_place(site_id)));
GRANT SELECT ON site_card_warning, site_stop TO app_admin;

REVOKE ALL ON FUNCTION site_contact_state(bigint, timestamptz), site_seen(bigint), next_sync_job(), site_may_have(bigint), site_open_cards(bigint),
  open_elsewhere(bigint), tell_site(bigint, bigint), save_site_stops(bigint, jsonb), let_site_in(bigint, text), plan_site_outage(bigint, int, text),
  site_servers(), watch_sites(timestamptz), site_place(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION open_elsewhere(bigint), tell_site(bigint, bigint), let_site_in(bigint, text), plan_site_outage(bigint, int, text), site_servers(),
  site_place(bigint) TO app_admin;
GRANT EXECUTE ON FUNCTION site_seen(bigint), next_sync_job(), save_site_stops(bigint, jsonb), watch_sites(timestamptz) TO app_sync;
COMMIT;
