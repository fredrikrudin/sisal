-- Documentation: forarbevis.md
-- Förarbevis (driving permit): levels per site or company, clearances, and the permit card (PostgreSQL 13+).
-- Run after security_reports.sql.
-- A förarbevis is its own issued_card (kind 'permit'). It shows the levels given where the ID card shows zones,
-- and never opens a door. Admins issue any level. An issuer issues a level only when the person holds an active
-- clearance for it, given by an admin or by another system through the API (source 'api:<system>').
BEGIN;

CREATE TABLE permit_level (
  id             int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  owner_site     bigint REFERENCES location(id),          -- a site, or
  owner_org      bigint REFERENCES organisation(id),      -- a company (own or partner)
  code           varchar(3)   NOT NULL CHECK (code ~ '^[A-Z0-9ÅÄÖ]{1,3}$'),
  name           varchar(40)  NOT NULL CHECK (length(btrim(name)) >= 2),
  description    varchar(200),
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

ALTER TABLE issued_card
  ADD kind varchar(6) NOT NULL DEFAULT 'id' CHECK (kind IN ('id','permit'));

CREATE TABLE issued_card_level (                          -- the levels printed on a förarbevis (1 to 5)
  card_id   bigint NOT NULL REFERENCES issued_card(id),
  level_id  int    NOT NULL REFERENCES permit_level(id),
  position  smallint NOT NULL CHECK (position BETWEEN 1 AND 5),
  PRIMARY KEY (card_id, level_id),
  UNIQUE (card_id, position)
);

CREATE FUNCTION check_card_level() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (SELECT kind FROM issued_card WHERE id = NEW.card_id) <> 'permit' THEN
    RAISE EXCEPTION 'Only a förarbevis carries levels';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON issued_card_level FOR EACH ROW EXECUTE FUNCTION check_card_level();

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
