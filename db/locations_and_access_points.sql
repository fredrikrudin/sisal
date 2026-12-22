-- Documentation: locations_and_access_points.md
-- Location hierarchy, access points and access limited by place (PostgreSQL 13+)
-- Run after the main schema, stamp_row() and history_and_access_log.sql.
-- Assumes access_right is empty: a location becomes mandatory for every right.
BEGIN;

CREATE TABLE location_type (
  id    smallint PRIMARY KEY,
  code  varchar(30) NOT NULL UNIQUE
);
INSERT INTO location_type VALUES
  (1,'organisation'),(2,'site'),(3,'area'),(4,'building'),
  (5,'floor'),(6,'room'),(7,'parking'),(8,'cabinet');

CREATE TABLE location (
  id          bigint PRIMARY KEY,
  public_ref  uuid         NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  parent_id   bigint       REFERENCES location(id),
  type_id     smallint     NOT NULL REFERENCES location_type(id),
  code        varchar(30)  NOT NULL,
  name        varchar(100) NOT NULL,
  environment varchar(12)  NOT NULL
              CHECK (environment IN ('indoor','outdoor','covered','underground')),
  zone_id     int          REFERENCES zone(id),  -- empty = inherit from parent
  status      smallint     NOT NULL DEFAULT 1,   -- 1 = active
  created_at timestamptz NOT NULL, created_by bigint NOT NULL REFERENCES actor(id),
  updated_at timestamptz,          updated_by bigint REFERENCES actor(id),
  row_version int NOT NULL,
  UNIQUE (parent_id, code)
);

-- Every ancestor/descendant pair, so lookups need no recursion
CREATE TABLE location_tree (
  ancestor_id   bigint   NOT NULL REFERENCES location(id),
  descendant_id bigint   NOT NULL REFERENCES location(id),
  depth         smallint NOT NULL,               -- 0 = itself
  PRIMARY KEY (descendant_id, ancestor_id)
);
CREATE INDEX ix_tree_down ON location_tree (ancestor_id, descendant_id);

CREATE FUNCTION maintain_location_tree() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF NEW.parent_id IS DISTINCT FROM OLD.parent_id OR NEW.id <> OLD.id THEN
      RAISE EXCEPTION 'A location cannot be moved; close it and create a new one';
    END IF;
    RETURN NULL;
  END IF;
  IF NEW.parent_id = NEW.id THEN
    RAISE EXCEPTION 'A location cannot be its own parent';
  END IF;
  INSERT INTO location_tree
  SELECT ancestor_id, NEW.id, depth + 1 FROM location_tree
   WHERE descendant_id = NEW.parent_id
  UNION ALL SELECT NEW.id, NEW.id, 0;
  RETURN NULL;
END $$;

-- A door, gate or turnstile leads from one location to another
CREATE TABLE access_point (
  id               bigint PRIMARY KEY,
  public_ref       uuid         NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  name             varchar(100) NOT NULL,
  kind             varchar(12)  NOT NULL
                   CHECK (kind IN ('door','gate','turnstile','barrier','airlock','lift')),
  from_location_id bigint       NOT NULL REFERENCES location(id),
  to_location_id   bigint       NOT NULL REFERENCES location(id),
  emergency_exit   boolean      NOT NULL DEFAULT false,
  status           smallint     NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL, created_by bigint NOT NULL REFERENCES actor(id),
  updated_at timestamptz,          updated_by bigint REFERENCES actor(id),
  row_version int NOT NULL,
  CHECK (from_location_id <> to_location_id)
);

CREATE TRIGGER trg_stamp   BEFORE INSERT OR UPDATE ON location     FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_stamp   BEFORE INSERT OR UPDATE ON access_point FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_tree    AFTER  INSERT OR UPDATE ON location     FOR EACH ROW EXECUTE FUNCTION maintain_location_tree();
CREATE TRIGGER trg_history AFTER  INSERT OR UPDATE ON location     FOR EACH ROW EXECUTE FUNCTION log_change();
CREATE TRIGGER trg_history AFTER  INSERT OR UPDATE ON access_point FOR EACH ROW EXECUTE FUNCTION log_change();

-- The nearest location with a zone decides
CREATE VIEW location_zone AS
SELECT DISTINCT ON (t.descendant_id) t.descendant_id AS location_id, l.zone_id
  FROM location_tree t JOIN location l ON l.id = t.ancestor_id
 WHERE l.zone_id IS NOT NULL
 ORDER BY t.descendant_id, t.depth;

-- A right is now: this kind of zone, within this place
ALTER TABLE access_right ADD location_id bigint NOT NULL REFERENCES location(id);
ALTER TABLE access_right DROP CONSTRAINT access_right_pkey;
ALTER TABLE access_right ADD PRIMARY KEY (person_id, zone_id, location_id, valid_from);

-- Does the person have the right to pass? Credentials, clearance and approval
-- are separate checks. Every location above must also be active.
CREATE FUNCTION has_access(p_person bigint, p_access_point bigint, p_at timestamptz DEFAULT now())
RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT 1
      FROM access_point ap
      JOIN location_zone lz ON lz.location_id = ap.to_location_id
      JOIN location_tree t  ON t.descendant_id = ap.to_location_id
      JOIN access_right ar  ON ar.location_id = t.ancestor_id AND ar.zone_id = lz.zone_id
     WHERE ap.id = p_access_point AND ap.status = 1
       AND ar.person_id = p_person AND ar.revoked_at IS NULL
       AND p_at >= ar.valid_from AND p_at < ar.valid_to
       AND NOT EXISTS (SELECT 1 FROM location_tree x JOIN location l ON l.id = x.ancestor_id
                        WHERE x.descendant_id = ap.to_location_id AND l.status <> 1)
  );
$$;

-- The access log also records the place
ALTER TABLE access_log ADD location_ref uuid NOT NULL;
CREATE INDEX ix_access_log_location ON access_log (location_ref, event_at);

CREATE OR REPLACE FUNCTION log_access() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE ev text := 'changed';
BEGIN
  IF TG_OP = 'INSERT' THEN ev := 'granted';
  ELSIF OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL THEN ev := 'revoked';
  END IF;
  INSERT INTO access_log (access_ref, person_ref, zone_ref, location_ref, event,
    valid_from, valid_to, reason, actor_ref, approver_ref)
  SELECT NEW.public_ref, p.public_ref, z.public_ref, l.public_ref, ev,
         NEW.valid_from, NEW.valid_to, NEW.revoke_reason, a.public_ref, ap.public_ref
    FROM person p
    JOIN zone z ON z.id = NEW.zone_id
    JOIN location l ON l.id = NEW.location_id
    JOIN actor a ON a.id = current_setting('app.actor_id')::bigint
    LEFT JOIN actor ap ON ap.id = NEW.approved_by
   WHERE p.id = NEW.person_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Unknown actor'; END IF;
  RETURN NULL;
END $$;

COMMIT;
