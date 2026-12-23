-- Documentation: driver_permit.md
-- Driver permit: levels per site or company, clearances, and the permit card (PostgreSQL 13+).
-- Run after security_reports.sql.
-- A driver permit is its own issued_card (kind 'permit'). It shows the levels given where the ID card shows zones,
-- and never opens a door: the kind comes from the card design, and prepare_site() leaves permits out. Admins issue any level. An issuer issues a level only when the person holds an active
-- clearance for it, given by an admin or by another system through the API (source 'api:<system>'). When a clearance ends, so
-- does every permit with that level.
BEGIN;

CREATE TABLE permit_level (
  id             int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  owner_site     bigint REFERENCES location(id),          -- a site, or
  owner_org      bigint REFERENCES organisation(id),      -- a company (own or partner)
  code           varchar(3)   NOT NULL CHECK (code ~ '^[A-Z0-9ÅÄÖ]{1,3}$'),
  name           varchar(40)  NOT NULL CHECK (length(btrim(name)) >= 2),
  description    varchar(200),
  vehicle        varchar(20)                              -- the symbol on the card, or none. The same names as in the web app
                 CHECK (vehicle IN ('car','van','lorry','bus','tractor','forklift','pallet_truck','wheel_loader','excavator',
                                    'mobile_crane','telehandler','lift')),
  retired_at     timestamptz,
  CHECK ((owner_site IS NULL) <> (owner_org IS NULL))
);
CREATE UNIQUE INDEX ux_level_site ON permit_level (owner_site, code) WHERE owner_site IS NOT NULL AND retired_at IS NULL;
CREATE UNIQUE INDEX ux_level_org  ON permit_level (owner_org, code)  WHERE owner_org IS NOT NULL AND retired_at IS NULL;

CREATE TABLE permit_clearance (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person_id    bigint       NOT NULL REFERENCES person(id),
  level_id     int          NOT NULL REFERENCES permit_level(id),
  source       varchar(80)  NOT NULL CHECK (source ~ '^(admin|api):.+'),   -- admin:<username> or api:<system>
  valid_to     timestamptz,
  note         varchar(200),
  revoked_at   timestamptz,
  revoked_by   varchar(80)
);
CREATE UNIQUE INDEX ux_clearance_live ON permit_clearance (person_id, level_id) WHERE revoked_at IS NULL;

CREATE TABLE issued_card_level (                          -- the levels printed on a driver permit (1 to 5)
  card_id   bigint NOT NULL REFERENCES issued_card(id),
  level_id  int    NOT NULL REFERENCES permit_level(id),
  position  smallint NOT NULL CHECK (position BETWEEN 1 AND 5),
  PRIMARY KEY (card_id, level_id),
  UNIQUE (card_id, position)
);

CREATE FUNCTION check_card_level() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (SELECT kind FROM issued_card WHERE id = NEW.card_id) <> 'permit' THEN
    RAISE EXCEPTION 'Only a driver permit carries levels';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON issued_card_level FOR EACH ROW EXECUTE FUNCTION check_card_level();

------------------------------------------------- A permit never outlasts a clearance for a level on it
ALTER TABLE issued_card DROP CONSTRAINT issued_card_end_reason_check,
  ADD CONSTRAINT issued_card_end_reason_check CHECK (end_reason IN
      ('cancelled','returned','lost','stolen','damaged','replaced','left','expired','clearance'));

-- Without a valid clearance, every permit with the level ends, also one that an admin issued without a clearance: somebody has
-- now said that the person may not drive. An earlier end date shortens the permits. A later one never extends them.
CREATE FUNCTION follow_clearance() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE x permit_clearance;
BEGIN
  SELECT * INTO x FROM permit_clearance WHERE person_id = NEW.person_id AND level_id = NEW.level_id
     AND revoked_at IS NULL AND (valid_to IS NULL OR valid_to > now());
  UPDATE issued_card c SET status = 'ended', ended_at = now(), end_reason = 'clearance'
   WHERE x.id IS NULL AND c.person_id = NEW.person_id AND c.status <> 'ended'
     AND EXISTS (SELECT 1 FROM issued_card_level l WHERE l.card_id = c.id AND l.level_id = NEW.level_id);
  UPDATE issued_card c SET valid_to = GREATEST(x.valid_to, c.valid_from + interval '1 second')
   WHERE x.valid_to < c.valid_to AND c.person_id = NEW.person_id AND c.status <> 'ended'
     AND EXISTS (SELECT 1 FROM issued_card_level l WHERE l.card_id = c.id AND l.level_id = NEW.level_id);
  RETURN NULL;
END $$;
-- At the end of the transaction, so that a clearance can be replaced: revoke the old one and add the new one together
CREATE CONSTRAINT TRIGGER trg_follow AFTER INSERT OR UPDATE ON permit_clearance DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION follow_clearance();

-- A level on a new permit: the permit ends with the clearance. Give order_card() that date too, so that it is printed
CREATE FUNCTION limit_permit() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  UPDATE issued_card c SET valid_to = x.valid_to FROM permit_clearance x
   WHERE c.id = NEW.card_id AND x.person_id = c.person_id AND x.level_id = NEW.level_id AND x.revoked_at IS NULL
     AND x.valid_to > now() AND x.valid_to < c.valid_to;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_limit AFTER INSERT ON issued_card_level FOR EACH ROW EXECUTE FUNCTION limit_permit();
REVOKE ALL ON FUNCTION follow_clearance(), limit_permit() FROM PUBLIC;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['permit_level','permit_clearance'] LOOP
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

REVOKE ALL ON permit_level, permit_clearance, issued_card_level FROM PUBLIC;
GRANT SELECT ON permit_level TO app_user;
GRANT SELECT, INSERT, UPDATE ON permit_level, permit_clearance TO app_admin;
GRANT SELECT, INSERT ON issued_card_level TO app_admin;

COMMIT;
