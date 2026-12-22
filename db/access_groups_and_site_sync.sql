-- Documentation: access_groups_and_site_sync.md
-- CENTRAL database: access groups, labels, MFA per zone, blocks and sync to sites (PostgreSQL 15+)
-- Run after data_access_rights.sql, as the owner of the tables.
BEGIN;

-- High security: never reached by accident, more factors, shorter offline time
ALTER TABLE zone
  ADD explicit_only boolean  NOT NULL DEFAULT false,   -- a group must name this zone or door
  ADD min_factors   smallint NOT NULL DEFAULT 1 CHECK (min_factors BETWEEN 1 AND 3), -- 2 = MFA
  ADD max_offline   interval NOT NULL DEFAULT '24 hours' CHECK (max_offline > interval '0');

---------------------------------------------------------------------- Labels
CREATE TABLE label (
  id   int PRIMARY KEY,
  code varchar(30)  NOT NULL UNIQUE,               -- 'blue', 'entrance'
  name varchar(100) NOT NULL
);
CREATE TABLE location_label (
  location_id bigint NOT NULL REFERENCES location(id),
  label_id    int    NOT NULL REFERENCES label(id),
  active      boolean NOT NULL DEFAULT true,
  PRIMARY KEY (location_id, label_id)
);
CREATE TABLE access_point_label (
  access_point_id bigint NOT NULL REFERENCES access_point(id),
  label_id        int    NOT NULL REFERENCES label(id),
  active          boolean NOT NULL DEFAULT true,
  PRIMARY KEY (access_point_id, label_id)
);

--------------------------------------------------------------- Access groups
CREATE TABLE access_group (
  id       bigint PRIMARY KEY,
  code     varchar(30)  NOT NULL UNIQUE,
  name     varchar(100) NOT NULL,
  owner_id bigint       NOT NULL REFERENCES person(id),
  status   smallint     NOT NULL DEFAULT 1
);

-- Everything filled in on one row must match. Any include opens, any exclude closes.
CREATE TABLE access_group_rule (
  id              bigint PRIMARY KEY,
  group_id        bigint     NOT NULL REFERENCES access_group(id),
  effect          varchar(7) NOT NULL CHECK (effect IN ('include','exclude')),
  location_id     bigint     REFERENCES location(id),        -- this place and everything below
  type_id         smallint   REFERENCES location_type(id),   -- e.g. parking
  label_id        int        REFERENCES label(id),           -- on the place or the door
  zone_id         int        REFERENCES zone(id),
  access_point_id bigint     REFERENCES access_point(id),    -- one single door
  active          boolean    NOT NULL DEFAULT true,
  CHECK (num_nonnulls(location_id, type_id, label_id, zone_id, access_point_id) > 0)
);
CREATE INDEX ix_group_rule ON access_group_rule (group_id) WHERE active;

CREATE TABLE access_group_member (
  person_id     bigint      NOT NULL REFERENCES person(id),
  group_id      bigint      NOT NULL REFERENCES access_group(id),
  valid_from    timestamptz NOT NULL,
  valid_to      timestamptz NOT NULL,
  approved_by   bigint      NOT NULL REFERENCES actor(id),
  revoked_at    timestamptz,
  revoke_reason varchar(200),
  PRIMARY KEY (person_id, group_id, valid_from),
  CHECK (valid_to > valid_from)
);

CREATE FUNCTION check_group_member() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM actor WHERE id = NEW.approved_by AND person_id = NEW.person_id) THEN
    RAISE EXCEPTION 'Nobody can approve their own access'; END IF;
  IF TG_OP = 'UPDATE' AND ((NEW.person_id, NEW.group_id, NEW.valid_from) IS DISTINCT FROM
       (OLD.person_id, OLD.group_id, OLD.valid_from) OR NEW.valid_to > OLD.valid_to
       OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NULL)) THEN
    RAISE EXCEPTION 'A membership can only be shortened or revoked'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON access_group_member
  FOR EACH ROW EXECUTE FUNCTION check_group_member();

-- UUID, date, actor and history columns, as on every other table
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['label','location_label','access_point_label','access_group',
      'access_group_rule','access_group_member'] LOOP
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
-- Type and label must be on the same place: "parking with blue label" is not
-- "parking inside a building with blue label"
CREATE FUNCTION rule_matches(r access_group_rule, p_door bigint, p_to bigint, p_zone int)
RETURNS boolean LANGUAGE sql STABLE SET search_path = public, pg_temp AS $$
  SELECT (r.access_point_id IS NULL OR r.access_point_id = p_door)
     AND (r.zone_id IS NULL OR r.zone_id = p_zone)
     AND (r.location_id IS NULL OR EXISTS (SELECT 1 FROM location_tree t
            WHERE t.descendant_id = p_to AND t.ancestor_id = r.location_id))
     AND ((r.type_id IS NULL AND r.label_id IS NULL) OR EXISTS (
            SELECT 1 FROM location_tree t JOIN location l ON l.id = t.ancestor_id
             WHERE t.descendant_id = p_to
               AND (r.type_id IS NULL OR l.type_id = r.type_id)
               AND (r.label_id IS NULL
                 OR EXISTS (SELECT 1 FROM location_label x
                             WHERE x.location_id = l.id AND x.label_id = r.label_id AND x.active)
                 OR EXISTS (SELECT 1 FROM access_point_label x
                             WHERE x.access_point_id = p_door AND x.label_id = r.label_id AND x.active))));
$$;

-- The doors each group opens. Also use it as a preview before changing a rule.
CREATE VIEW access_group_door WITH (security_invoker = true) AS
SELECT g.id AS group_id, ap.id AS access_point_id
  FROM access_group g
  CROSS JOIN access_point ap
  JOIN location_zone lz ON lz.location_id = ap.to_location_id
  JOIN zone z ON z.id = lz.zone_id
 WHERE g.status = 1
   AND EXISTS (SELECT 1 FROM access_group_rule r
        WHERE r.group_id = g.id AND r.active AND r.effect = 'include'
          AND rule_matches(r, ap.id, ap.to_location_id, lz.zone_id)
          AND (NOT z.explicit_only OR r.zone_id IS NOT NULL OR r.access_point_id IS NOT NULL))
   AND NOT EXISTS (SELECT 1 FROM access_group_rule r
        WHERE r.group_id = g.id AND r.active AND r.effect = 'exclude'
          AND rule_matches(r, ap.id, ap.to_location_id, lz.zone_id));

--------------------------------------------------------------- Blocked people
CREATE TABLE person_block (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person_id  bigint       NOT NULL REFERENCES person(id),
  reason     varchar(200) NOT NULL,
  blocked_at timestamptz  NOT NULL DEFAULT now(),
  lifted_at  timestamptz
);
CREATE UNIQUE INDEX ux_block_active ON person_block (person_id) WHERE lifted_at IS NULL;

-- Every valid way through every door: direct rights and groups together
CREATE VIEW door_right WITH (security_invoker = true) AS
WITH src AS (
  SELECT ar.public_ref AS source_ref, ar.person_id, ap.id AS access_point_id, ar.valid_from, ar.valid_to
    FROM access_right ar
    JOIN location_tree t  ON t.ancestor_id = ar.location_id
    JOIN location_zone lz ON lz.location_id = t.descendant_id AND lz.zone_id = ar.zone_id
    JOIN access_point ap  ON ap.to_location_id = t.descendant_id
   WHERE ar.revoked_at IS NULL
  UNION ALL
  SELECT m.public_ref, m.person_id, d.access_point_id, m.valid_from, m.valid_to
    FROM access_group_member m
    JOIN access_group_door d ON d.group_id = m.group_id
   WHERE m.revoked_at IS NULL)
SELECT s.*, z.min_factors, z.max_offline
  FROM src s
  JOIN access_point ap  ON ap.id = s.access_point_id AND ap.status = 1
  JOIN location_zone lz ON lz.location_id = ap.to_location_id
  JOIN zone z           ON z.id = lz.zone_id
 WHERE NOT EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = s.person_id AND b.lifted_at IS NULL)
   AND NOT EXISTS (SELECT 1 FROM location_tree x JOIN location l ON l.id = x.ancestor_id
                    WHERE x.descendant_id = ap.to_location_id AND l.status <> 1);

CREATE OR REPLACE FUNCTION has_access(p_person bigint, p_access_point bigint, p_at timestamptz DEFAULT now())
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM door_right d WHERE d.person_id = p_person
    AND d.access_point_id = p_access_point AND p_at >= d.valid_from AND p_at < d.valid_to);
$$;

--------------------------------------------------------------- Sync to sites
CREATE TABLE site_node (                             -- a site with its own database
  id          bigint PRIMARY KEY,
  location_id bigint      NOT NULL UNIQUE REFERENCES location(id),
  public_key  bytea       NOT NULL,                  -- the site proves who it is
  version     bigint      NOT NULL DEFAULT 0,
  enabled     boolean     NOT NULL DEFAULT true,
  fetched_to  bigint      NOT NULL DEFAULT 0,        -- last version the site has confirmed
  fetched_at  timestamptz
);
CREATE TABLE site_state (                            -- what the site should have right now
  site_id    bigint NOT NULL REFERENCES site_node(id),
  source_ref uuid   NOT NULL,
  door_ref   uuid   NOT NULL,
  row_data   jsonb  NOT NULL,
  PRIMARY KEY (site_id, source_ref, door_ref)
);
CREATE TABLE site_change (
  site_id    bigint NOT NULL REFERENCES site_node(id),
  version    bigint NOT NULL,
  source_ref uuid   NOT NULL,
  door_ref   uuid   NOT NULL,
  row_data   jsonb,                                  -- empty = remove
  PRIMARY KEY (site_id, version, source_ref, door_ref)
);

-- Compares the rules now with what the site has, and saves only the difference
CREATE FUNCTION prepare_site(p_site bigint) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; v bigint; n int;
BEGIN
  SELECT * INTO s FROM site_node WHERE id = p_site FOR UPDATE;
  IF s.id IS NULL OR NOT s.enabled THEN RAISE EXCEPTION 'Unknown or disabled site'; END IF;
  v := s.version + 1;
  WITH want AS MATERIALIZED (
    SELECT d.source_ref, ap.public_ref AS door_ref, jsonb_build_object(
        'person', p.public_ref, 'from', extract(epoch FROM d.valid_from), 'to', extract(epoch FROM d.valid_to),
        'factors', d.min_factors, 'offline', extract(epoch FROM d.max_offline)) AS row_data
      FROM door_right d
      JOIN access_point ap ON ap.id = d.access_point_id
      JOIN location_tree t ON t.descendant_id = ap.to_location_id AND t.ancestor_id = s.location_id
      JOIN person p ON p.id = d.person_id
     WHERE d.valid_to > now()
  ), diff AS (
    INSERT INTO site_change
    SELECT p_site, v, COALESCE(w.source_ref, h.source_ref), COALESCE(w.door_ref, h.door_ref), w.row_data
      FROM want w FULL JOIN (SELECT * FROM site_state WHERE site_id = p_site) h
        ON h.source_ref = w.source_ref AND h.door_ref = w.door_ref
     WHERE w.row_data IS DISTINCT FROM h.row_data
    RETURNING 1)
  SELECT count(*) INTO n FROM diff;
  IF n = 0 THEN RETURN s.version; END IF;
  DELETE FROM site_state h USING site_change c WHERE h.site_id = p_site AND c.site_id = p_site
     AND c.version = v AND c.row_data IS NULL AND c.source_ref = h.source_ref AND c.door_ref = h.door_ref;
  INSERT INTO site_state SELECT site_id, source_ref, door_ref, row_data FROM site_change
   WHERE site_id = p_site AND version = v AND row_data IS NOT NULL
  ON CONFLICT (site_id, source_ref, door_ref) DO UPDATE SET row_data = EXCLUDED.row_data;
  UPDATE site_node SET version = v WHERE id = p_site;
  RETURN v;
END $$;

-- Called when a site asks. The application signs the result with the HSM key.
CREATE FUNCTION fetch_package(p_site bigint, p_since bigint) RETURNS jsonb LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v bigint; c jsonb; r uuid;
BEGIN
  v := prepare_site(p_site);
  IF p_since < 0 OR p_since > v THEN RAISE EXCEPTION 'The site is ahead of central: investigate'; END IF;
  SELECT l.public_ref INTO r FROM site_node s JOIN location l ON l.id = s.location_id WHERE s.id = p_site;
  -- only the latest change per row since the version the site already has
  SELECT COALESCE(jsonb_agg(jsonb_build_object('source', source_ref, 'door', door_ref, 'row', row_data)), '[]')
    INTO c FROM (SELECT DISTINCT ON (source_ref, door_ref) source_ref, door_ref, row_data
                   FROM site_change WHERE site_id = p_site AND version > p_since
                  ORDER BY source_ref, door_ref, version DESC) x;
  UPDATE site_node SET fetched_to = p_since, fetched_at = now() WHERE id = p_site;
  RETURN jsonb_build_object('site', r, 'since', p_since, 'version', v,
                            'made_at', extract(epoch FROM clock_timestamp()), 'changes', c);
END $$;

-- Blocks a person and prepares every site at once. The application then pushes the packages.
CREATE FUNCTION block_person(p_person bigint, p_reason text) RETURNS TABLE (site_id bigint, version bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  INSERT INTO person_block (person_id, reason) VALUES (p_person, p_reason)
  ON CONFLICT (person_id) WHERE lifted_at IS NULL DO NOTHING;
  RETURN QUERY SELECT s.id, prepare_site(s.id) FROM site_node s WHERE s.enabled ORDER BY s.id;
END $$;

------------------------------------------------ Logs stay at the site
-- Central gets only a seal: how many events, and a hash that reveals later changes
CREATE TABLE site_log_seal (
  site_id     bigint      NOT NULL REFERENCES site_node(id),
  last_seq    bigint      NOT NULL,
  last_hash   bytea       NOT NULL CHECK (length(last_hash) = 32),
  received_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (site_id, last_seq)
);
-- Reading a site's log from outside needs a reason and a second person
CREATE TABLE site_log_request (
  id           bigint PRIMARY KEY,
  site_id      bigint       NOT NULL REFERENCES site_node(id),
  requested_by bigint       NOT NULL REFERENCES person(id),
  reason       varchar(200) NOT NULL CHECK (length(trim(reason)) >= 5),
  from_time    timestamptz  NOT NULL,
  to_time      timestamptz  NOT NULL,
  approved_by  bigint       REFERENCES person(id),
  approved_at  timestamptz,
  CHECK (to_time > from_time),
  CHECK (approved_by <> requested_by)
);
CREATE FUNCTION receive_seal(p_site bigint, p_seq bigint, p_hash bytea) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE o site_log_seal;
BEGIN
  PERFORM 1 FROM site_node WHERE id = p_site FOR UPDATE;
  SELECT * INTO o FROM site_log_seal WHERE site_id = p_site ORDER BY last_seq DESC LIMIT 1;
  IF p_seq < o.last_seq OR (p_seq = o.last_seq AND p_hash <> o.last_hash) THEN
    RAISE EXCEPTION 'The site log has been shortened or changed: investigate'; END IF;
  INSERT INTO site_log_seal (site_id, last_seq, last_hash) VALUES (p_site, p_seq, p_hash) ON CONFLICT DO NOTHING;
END $$;

----------------------- Access log for groups, and the usual common columns
ALTER TABLE access_log ADD group_ref uuid;
ALTER TABLE access_log DROP CONSTRAINT access_log_target;
ALTER TABLE access_log ADD CONSTRAINT access_log_target CHECK (
  num_nonnulls(service_role_ref, zone_ref, group_ref) = 1 AND (zone_ref IS NULL) = (location_ref IS NULL));

CREATE FUNCTION log_group_access() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE ev text := 'changed';
BEGIN
  IF TG_OP = 'INSERT' THEN ev := 'granted';
  ELSIF OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL THEN ev := 'revoked'; END IF;
  INSERT INTO access_log (access_ref, person_ref, group_ref, event, valid_from, valid_to, reason, actor_ref, approver_ref)
  SELECT NEW.public_ref, p.public_ref, g.public_ref, ev, NEW.valid_from, NEW.valid_to, NEW.revoke_reason, a.public_ref, ap.public_ref
    FROM person p JOIN access_group g ON g.id = NEW.group_id
    JOIN actor a ON a.id = current_setting('app.actor_id')::bigint
    JOIN actor ap ON ap.id = NEW.approved_by
   WHERE p.id = NEW.person_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Unknown actor'; END IF;
  RETURN NULL;
END $$;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['person_block','site_log_request'] LOOP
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
CREATE TRIGGER trg_access AFTER INSERT OR UPDATE ON access_group_member
  FOR EACH ROW EXECUTE FUNCTION log_group_access();

REVOKE ALL ON FUNCTION prepare_site(bigint), fetch_package(bigint,bigint), block_person(bigint,text),
  receive_seal(bigint,bigint,bytea), has_access(bigint,bigint,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fetch_package(bigint,bigint), receive_seal(bigint,bigint,bytea) TO app_sync;
COMMIT;
