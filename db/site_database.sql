-- Documentation: site_database.md
-- SITE database: one per site. Its own copy of rights and its own log (PostgreSQL 13+)
BEGIN;
CREATE TABLE site_config (
  one       boolean PRIMARY KEY DEFAULT true CHECK (one),
  site_ref  uuid        NOT NULL,
  term      int         NOT NULL DEFAULT 0,        -- which primary the site follows
  version   bigint      NOT NULL DEFAULT 0,
  synced_at timestamptz                              -- when central made the latest package
);
CREATE TABLE site_link (                             -- the connection to central, kept by tools/sisal_site.py
  one         boolean PRIMARY KEY DEFAULT true CHECK (one),
  node        varchar(30)  NOT NULL,                -- the name of this server
  site_name   varchar(60)  NOT NULL,
  central     varchar(200) NOT NULL,                -- the address it calls
  last_try    timestamptz,
  last_ok     timestamptz,                          -- when central last agreed on what the site has
  last_error  varchar(300),                         -- empty after a round that worked
  sync_wanted timestamptz                           -- set it to now() to sync at once. The program looks every second
);
CREATE TABLE local_right (
  source_ref  uuid NOT NULL, door_ref uuid NOT NULL, person_ref uuid NOT NULL,
  valid_from  timestamptz NOT NULL, valid_to timestamptz NOT NULL,
  min_factors smallint NOT NULL, max_offline interval NOT NULL,
  PRIMARY KEY (source_ref, door_ref)
);
CREATE INDEX ix_local_right ON local_right (door_ref, person_ref);
CREATE TABLE local_card (                            -- cards that are valid; all others are refused
  card_ref   uuid PRIMARY KEY, person_ref uuid NOT NULL,
  valid_from timestamptz NOT NULL, valid_to timestamptz NOT NULL
);
CREATE TABLE local_card_block (                      -- one card stopped by the guard; a sync never removes it
  card_ref uuid PRIMARY KEY, reason varchar(200) NOT NULL, blocked_at timestamptz NOT NULL DEFAULT now(),
  made_by  varchar(100) NOT NULL DEFAULT 'server'    -- username of the one who stopped it, see site_admin.sql
);
CREATE TABLE local_block (                           -- set by the guard; a sync never removes it
  person_ref uuid PRIMARY KEY, reason varchar(200) NOT NULL, blocked_at timestamptz NOT NULL DEFAULT now(),
  made_by    varchar(100) NOT NULL DEFAULT 'server'
);
CREATE TABLE site_event (
  seq        bigint PRIMARY KEY,
  event_at   timestamptz NOT NULL,
  door_ref   uuid NOT NULL,
  card_ref   uuid,                                   -- empty if the reader could not verify a card
  person_ref uuid,                                   -- empty for an unknown card
  result     varchar(20) NOT NULL,
  prev_hash  bytea NOT NULL,
  hash       bytea NOT NULL
);

CREATE FUNCTION event_hash(e site_event) RETURNS bytea LANGUAGE sql IMMUTABLE AS $$
  SELECT sha256(e.prev_hash || convert_to(concat_ws('|', e.seq, extract(epoch FROM e.event_at), e.door_ref,
                COALESCE(e.card_ref::text, '-'), COALESCE(e.person_ref::text, '-'), e.result), 'UTF8'));
$$;
CREATE FUNCTION protect_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'The log cannot be changed'; END $$;
CREATE TRIGGER trg_protect BEFORE UPDATE OR DELETE ON site_event FOR EACH ROW EXECUTE FUNCTION protect_event();

CREATE FUNCTION add_event(p_door uuid, p_card uuid, p_person uuid, p_result text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE l site_event; e site_event;
BEGIN
  PERFORM pg_advisory_xact_lock(4711);
  SELECT * INTO l FROM site_event ORDER BY seq DESC LIMIT 1;
  e.seq := COALESCE(l.seq, 0) + 1;  e.event_at := clock_timestamp();
  e.door_ref := p_door;  e.card_ref := p_card;  e.person_ref := p_person;  e.result := p_result;
  e.prev_hash := COALESCE(l.hash, '\x00');  e.hash := event_hash(e);
  INSERT INTO site_event VALUES (e.*);
END $$;

-- First faulty event, or empty if the log is unbroken
CREATE FUNCTION first_broken_event() RETURNS bigint LANGUAGE sql STABLE AS $$
  SELECT min(seq) FROM (SELECT e.seq, e.hash = event_hash(e) AS ok,
      e.prev_hash = COALESCE(lag(e.hash) OVER (ORDER BY e.seq), '\x00') AS linked,
      e.seq = row_number() OVER (ORDER BY e.seq) AS complete FROM site_event e) x
   WHERE NOT (ok AND linked AND complete);
$$;

-- The application must verify the signature BEFORE calling this, with the key of the server
-- named in 'node'. The site always follows the primary for rights, but keeps its own blocks and log.
CREATE FUNCTION apply_package(p jsonb) RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE c site_config; made timestamptz := to_timestamp((p->>'made_at')::numeric);
BEGIN
  SELECT * INTO c FROM site_config FOR UPDATE;
  IF (p->>'site')::uuid IS DISTINCT FROM c.site_ref THEN RAISE EXCEPTION 'Package is for another site'; END IF;
  IF (p->>'term')::int IS NULL OR (p->>'term')::int < c.term THEN
    RAISE EXCEPTION 'Package is from an old primary'; END IF;
  IF (p->>'full')::boolean IS NOT TRUE AND ((p->>'term')::int <> c.term OR (p->>'since')::bigint IS DISTINCT FROM c.version) THEN
    RAISE EXCEPTION 'Wrong starting point, ask for changes since version %', c.version; END IF;
  IF made IS NULL OR made > clock_timestamp() + interval '5 minutes'
     OR ((p->>'term')::int = c.term AND made <= c.synced_at) THEN
    RAISE EXCEPTION 'Old or wrongly dated package'; END IF;
  IF (p->>'full')::boolean THEN DELETE FROM local_right; DELETE FROM local_card;
  ELSE
    DELETE FROM local_right r USING jsonb_array_elements(p->'changes') x
     WHERE r.source_ref = (x->>'source')::uuid AND r.door_ref = (x->>'door')::uuid;
    DELETE FROM local_card c2 USING jsonb_array_elements(p->'changes') x
     WHERE c2.card_ref = (x->>'source')::uuid AND (x->>'door')::uuid = '00000000-0000-0000-0000-000000000000';
  END IF;
  INSERT INTO local_card
  SELECT (x->>'source')::uuid, (x->'row'->>'person')::uuid,
         to_timestamp((x->'row'->>'from')::numeric), to_timestamp((x->'row'->>'to')::numeric)
    FROM jsonb_array_elements(p->'changes') x WHERE jsonb_typeof(x->'row') = 'object' AND x->'row' ? 'card';
  INSERT INTO local_right
  SELECT (x->>'source')::uuid, (x->>'door')::uuid, (x->'row'->>'person')::uuid,
         to_timestamp((x->'row'->>'from')::numeric), to_timestamp((x->'row'->>'to')::numeric),
         (x->'row'->>'factors')::smallint, make_interval(secs => (x->'row'->>'offline')::float8)
    FROM jsonb_array_elements(p->'changes') x WHERE jsonb_typeof(x->'row') = 'object' AND NOT x->'row' ? 'card';
  UPDATE site_config SET term = (p->>'term')::int, version = (p->>'version')::bigint, synced_at = made;
  RETURN (p->>'version')::bigint;
END $$;

-- What the site has, for central to compare with what it sent. The lines are written the same way by site_digest() in
-- site_attach.sql and by lines() in web/sisal_web/site_link.py. No names, and nothing about the events but their number and last hash.
CREATE FUNCTION site_report() RETURNS jsonb LANGUAGE sql STABLE AS $$
  WITH l AS (
    SELECT 'R' AS kind, concat_ws('|', 'R', source_ref, door_ref, person_ref, floor(extract(epoch FROM valid_from))::bigint,
                                  floor(extract(epoch FROM valid_to))::bigint, min_factors, floor(extract(epoch FROM max_offline))::bigint) AS line FROM local_right
    UNION ALL
    SELECT 'C', concat_ws('|', 'C', card_ref, person_ref, floor(extract(epoch FROM valid_from))::bigint, floor(extract(epoch FROM valid_to))::bigint) FROM local_card)
  SELECT jsonb_build_object('site', c.site_ref, 'term', c.term, 'version', c.version,
           'rights', (SELECT count(*) FROM l WHERE kind = 'R'), 'cards', (SELECT count(*) FROM l WHERE kind = 'C'),
           'digest', (SELECT encode(sha256(convert_to(COALESCE(string_agg(line, chr(10) ORDER BY line COLLATE "C"), ''), 'UTF8')), 'hex') FROM l),
           'seq', COALESCE(e.seq, 0), 'hash', COALESCE(encode(e.hash, 'hex'), ''), 'broken', first_broken_event())
    FROM site_config c LEFT JOIN LATERAL (SELECT seq, hash FROM site_event ORDER BY seq DESC LIMIT 1) e ON true;
$$;

-- The whole door decision: card, blocks, right, freshness and number of factors. Always logs.
-- Only 'allow' means yes; anything else, or an error, keeps the door locked.
-- p_card:  reference read from the chip AFTER the reader has proved that the card is genuine.
--          Empty if that failed. The card itself counts as the factor "have".
-- p_extra: other kinds already proven: 2 know (PIN), 3 are (biometrics)
CREATE FUNCTION check_card(p_door uuid, p_card uuid, p_extra smallint[] DEFAULT '{}') RETURNS text LANGUAGE plpgsql AS $$
DECLARE res text; c local_card; age interval; n int; t timestamptz := clock_timestamp();
BEGIN
  SELECT t - synced_at INTO age FROM site_config;
  SELECT 1 + count(DISTINCT f) INTO n FROM unnest(p_extra) f WHERE f IN (2,3);
  SELECT * INTO c FROM local_card WHERE card_ref = p_card;
  IF p_card IS NULL THEN res := 'not_genuine';
  ELSIF EXISTS (SELECT 1 FROM local_card_block WHERE card_ref = p_card) THEN res := 'card_blocked';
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
