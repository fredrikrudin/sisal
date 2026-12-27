-- Documentation: site_offline_local.md
-- SITE database: what the site does while central cannot be reached (PostgreSQL 13+)
-- Run after site_database.sql, in each site's own database. Never in the central one.
BEGIN;

---------------------------------------------------------- Contact with central
CREATE TABLE site_contact (
  one        boolean PRIMARY KEY DEFAULT true CHECK (one),
  last_ok    timestamptz,                            -- the latest round that worked, by the site's clock
  last_try   timestamptz,
  failures   int         NOT NULL DEFAULT 0,         -- failed rounds in a row
  next_try   timestamptz,
  last_error varchar(200),
  clock_mark timestamptz NOT NULL DEFAULT clock_timestamp()   -- the clock has been here, so it must not show less
);
INSERT INTO site_contact DEFAULT VALUES;

-- The mark follows the clock forward and never back. A little is allowed, since time servers adjust the clock.
CREATE FUNCTION clock_ok() RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE t timestamptz := clock_timestamp(); m timestamptz;
BEGIN
  SELECT clock_mark INTO m FROM site_contact;
  IF m IS NULL OR t < m - interval '6 minutes' THEN RETURN false; END IF;      -- no row counts as wrong
  IF t > m + interval '1 minute' THEN UPDATE site_contact SET clock_mark = GREATEST(clock_mark, t); END IF;
  RETURN true;
END $$;

-- A signed package proves what time it is, so it also clears a mark from a clock that was once too far ahead.
CREATE FUNCTION set_clock_mark() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.synced_at IS NOT NULL THEN UPDATE site_contact SET clock_mark = NEW.synced_at; END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_clock AFTER INSERT OR UPDATE OF synced_at ON site_config FOR EACH ROW EXECUTE FUNCTION set_clock_mark();

-- The site program calls one of these after every round.
CREATE FUNCTION contact_ok() RETURNS void LANGUAGE sql AS $$
  UPDATE site_contact SET last_ok = clock_timestamp(), last_try = clock_timestamp(), failures = 0, next_try = NULL, last_error = NULL;
$$;
-- Returns the seconds to wait: 10, 20, 40, 80 and then 120, each up to a quarter longer by chance, so that
-- sites that lost contact together do not all come back in the same second.
CREATE FUNCTION contact_failed(p_error text) RETURNS numeric LANGUAGE plpgsql AS $$
DECLARE n int; pause numeric;
BEGIN
  PERFORM clock_ok();                                -- moves the mark on, also when nobody uses a door
  UPDATE site_contact SET failures = failures + 1 RETURNING failures INTO n;
  pause := round((LEAST(10 * 2 ^ LEAST(n - 1, 10), 120) * (1 + random() / 4))::numeric, 1);
  UPDATE site_contact SET last_try = clock_timestamp(), last_error = left(p_error, 200),
         next_try = clock_timestamp() + make_interval(secs => pause::float8);
  RETURN pause;
END $$;

-- For the site's own page. The states and their limits are the same as in central (site_offline.sql).
-- The doors go by the age of the package, not by the state: "limits" says when each kind of door stops.
CREATE FUNCTION site_connection() RETURNS jsonb LANGUAGE sql STABLE AS $$
  SELECT jsonb_build_object(
    'state', CASE WHEN c.last_ok IS NULL THEN 'never'
                  WHEN t.now - c.last_ok <= interval '5 minutes'  THEN 'online'
                  WHEN t.now - c.last_ok <= interval '15 minutes' THEN 'late'
                  WHEN t.now - c.last_ok <= interval '4 hours'    THEN 'offline' ELSE 'down' END,
    'last_ok', c.last_ok, 'last_try', c.last_try, 'failures', c.failures, 'next_try', c.next_try, 'last_error', c.last_error,
    'package_made_at', s.synced_at, 'version', s.version,
    'clock_ok', t.now >= c.clock_mark - interval '6 minutes',
    'limits', (SELECT COALESCE(jsonb_agg(jsonb_build_object('hours', round(extract(epoch FROM l.max_offline) / 3600, 2), 'doors', l.doors,
                 'stops_at', s.synced_at + l.max_offline, 'stopped', s.synced_at IS NULL OR t.now > s.synced_at + l.max_offline) ORDER BY l.max_offline), '[]')
                 FROM (SELECT max_offline, count(DISTINCT door_ref) AS doors FROM local_right GROUP BY max_offline) l))
    FROM (SELECT clock_timestamp() AS now) t CROSS JOIN site_contact c LEFT JOIN site_config s ON true;
$$;

-- What the guards have stopped here, for central to see. Sent as a whole every time, so nothing is lost on the way.
CREATE FUNCTION local_stops() RETURNS jsonb LANGUAGE sql STABLE AS $$
  SELECT COALESCE(jsonb_agg(x ORDER BY x->>'at', x->>'ref'), '[]') FROM (
    SELECT jsonb_build_object('kind', 'card', 'ref', b.card_ref, 'reason', b.reason, 'by', to_jsonb(b)->>'made_by', 'at', b.blocked_at) FROM local_card_block b
    UNION ALL
    SELECT jsonb_build_object('kind', 'person', 'ref', b.person_ref, 'reason', b.reason, 'by', to_jsonb(b)->>'made_by', 'at', b.blocked_at) FROM local_block b) s(x);
$$;

------------------------------------------------------------- The door decision
-- As in site_database.sql, plus the clock. Without that check, whoever turned the clock back could keep old rights valid.
CREATE OR REPLACE FUNCTION check_card(p_door uuid, p_card uuid, p_extra smallint[] DEFAULT '{}') RETURNS text LANGUAGE plpgsql AS $$
DECLARE res text; c local_card; age interval; n int; t timestamptz := clock_timestamp();
BEGIN
  SELECT t - synced_at INTO age FROM site_config;
  SELECT 1 + count(DISTINCT f) INTO n FROM unnest(p_extra) f WHERE f IN (2,3);
  SELECT * INTO c FROM local_card WHERE card_ref = p_card;
  IF p_card IS NULL THEN res := 'not_genuine';
  ELSIF EXISTS (SELECT 1 FROM local_card_block WHERE card_ref = p_card) THEN res := 'card_blocked';
  ELSIF NOT clock_ok() THEN res := 'clock_wrong';
  ELSIF c.card_ref IS NULL THEN res := 'card_not_valid';
  ELSIF t < c.valid_from OR t >= c.valid_to THEN res := 'card_expired';
  ELSIF EXISTS (SELECT 1 FROM local_block WHERE person_ref = c.person_ref) THEN res := 'blocked';
  ELSE
    SELECT CASE WHEN count(*) = 0 THEN 'no_right'
                WHEN NOT COALESCE(bool_or(age <= max_offline), false) THEN 'data_too_old'
                WHEN NOT bool_or(age <= max_offline AND n >= min_factors) THEN 'more_factors'
                ELSE 'allow' END INTO res
      FROM local_right WHERE door_ref = p_door AND person_ref = c.person_ref AND t >= valid_from AND t < valid_to;
  END IF;
  PERFORM add_event(p_door, p_card, c.person_ref, res);
  RETURN res;
END $$;
COMMIT;
