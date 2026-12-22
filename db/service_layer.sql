-- Documentation: service_layer.md
-- Service layer above sites: physical, IT, cloud and more (PostgreSQL 13+)
-- Run after locations_and_access_points.sql.
BEGIN;

CREATE TABLE service_type (
  id   smallint PRIMARY KEY,
  code varchar(30) NOT NULL UNIQUE
);
INSERT INTO service_type VALUES
  (1,'physical'),(2,'it_system'),(3,'cloud'),(4,'network'),(5,'ot'),(6,'function');

CREATE TABLE service (
  id              bigint PRIMARY KEY,
  type_id         smallint     NOT NULL REFERENCES service_type(id),
  code            varchar(30)  NOT NULL UNIQUE,
  name            varchar(100) NOT NULL,
  owner_id        bigint       NOT NULL REFERENCES person(id),
  confidentiality smallint     NOT NULL CHECK (confidentiality BETWEEN 1 AND 4),
  integrity       smallint     NOT NULL CHECK (integrity       BETWEEN 1 AND 4),
  availability    smallint     NOT NULL CHECK (availability    BETWEEN 1 AND 4),
  status          smallint     NOT NULL DEFAULT 1   -- 1 = active
);

-- Where a service applies, or where its equipment stands
CREATE TABLE service_location (
  service_id  bigint      NOT NULL REFERENCES service(id),
  location_id bigint      NOT NULL REFERENCES location(id),
  relation    varchar(10) NOT NULL CHECK (relation IN ('covers','hosted_in')),
  PRIMARY KEY (service_id, location_id, relation)
);

CREATE TABLE service_dependency (
  service_id    bigint NOT NULL REFERENCES service(id),
  depends_on_id bigint NOT NULL REFERENCES service(id),
  PRIMARY KEY (service_id, depends_on_id),
  CHECK (service_id <> depends_on_id)
);

-- What a person can be in a service, e.g. reader, user, administrator
CREATE TABLE service_role (
  id          bigint PRIMARY KEY,
  service_id  bigint       NOT NULL REFERENCES service(id),
  code        varchar(30)  NOT NULL,
  name        varchar(100) NOT NULL,
  privileged  boolean      NOT NULL DEFAULT false,
  max_days    int          CHECK (max_days > 0),    -- empty = no limit
  external_id varchar(200),                         -- e.g. group ID in the identity platform
  UNIQUE (service_id, code),
  CHECK (NOT privileged OR max_days IS NOT NULL)    -- admin rights always expire
);

CREATE TABLE service_access (
  person_id     bigint      NOT NULL REFERENCES person(id),
  role_id       bigint      NOT NULL REFERENCES service_role(id),
  valid_from    timestamptz NOT NULL,
  valid_to      timestamptz NOT NULL,
  approved_at   timestamptz NOT NULL,
  approved_by   bigint      NOT NULL REFERENCES actor(id),
  revoked_at    timestamptz,
  revoked_by    bigint      REFERENCES actor(id),
  revoke_reason varchar(200),
  PRIMARY KEY (person_id, role_id, valid_from),
  CHECK (valid_to > valid_from)
);
CREATE INDEX ix_service_access_role ON service_access (role_id, valid_to);

CREATE FUNCTION check_service_access() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d int;
BEGIN
  SELECT max_days INTO d FROM service_role WHERE id = NEW.role_id;
  IF d IS NOT NULL AND NEW.valid_to > NEW.valid_from + make_interval(days => d) THEN
    RAISE EXCEPTION 'This role can be granted for at most % days', d;
  END IF;
  IF EXISTS (SELECT 1 FROM actor WHERE id = NEW.approved_by AND person_id = NEW.person_id) THEN
    RAISE EXCEPTION 'Nobody can approve their own access';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON service_access
  FOR EACH ROW EXECUTE FUNCTION check_service_access();

-- Same UUID, date, actor and history columns as every other table
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['service','service_location','service_dependency',
                           'service_role','service_access'] LOOP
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

-- Approval rules can now also apply to a service role
ALTER TABLE approval_rule ADD service_role_id bigint REFERENCES service_role(id);
ALTER TABLE approval_rule DROP CONSTRAINT approval_rule_check;
ALTER TABLE approval_rule ADD CONSTRAINT approval_rule_target
  CHECK (num_nonnulls(zone_id, action_code, service_role_id) = 1);

-- One access log for both kinds: either zone + place, or service role
ALTER TABLE access_log
  ALTER zone_ref DROP NOT NULL,
  ALTER location_ref DROP NOT NULL,
  ADD service_role_ref uuid,
  ADD CONSTRAINT access_log_target CHECK (
    (service_role_ref IS NULL     AND zone_ref IS NOT NULL AND location_ref IS NOT NULL) OR
    (service_role_ref IS NOT NULL AND zone_ref IS NULL     AND location_ref IS NULL));

CREATE FUNCTION log_service_access() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE ev text := 'changed';
BEGIN
  IF TG_OP = 'INSERT' THEN ev := 'granted';
  ELSIF OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL THEN ev := 'revoked';
  END IF;
  INSERT INTO access_log (access_ref, person_ref, service_role_ref, event,
    valid_from, valid_to, reason, actor_ref, approver_ref)
  SELECT NEW.public_ref, p.public_ref, r.public_ref, ev,
         NEW.valid_from, NEW.valid_to, NEW.revoke_reason, a.public_ref, ap.public_ref
    FROM person p
    JOIN service_role r ON r.id = NEW.role_id
    JOIN actor a  ON a.id = current_setting('app.actor_id')::bigint
    JOIN actor ap ON ap.id = NEW.approved_by
   WHERE p.id = NEW.person_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Unknown actor'; END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_access AFTER INSERT OR UPDATE ON service_access
  FOR EACH ROW EXECUTE FUNCTION log_service_access();

-- Everything a person has right now, physical and digital
CREATE VIEW current_access AS
SELECT ar.person_id, 'physical'::varchar AS service_type, l.name AS target,
       'zone ' || ar.zone_id AS access, ar.valid_to
  FROM access_right ar JOIN location l ON l.id = ar.location_id
 WHERE ar.revoked_at IS NULL AND l.status = 1
   AND now() >= ar.valid_from AND now() < ar.valid_to
UNION ALL
SELECT sa.person_id, st.code, s.name, r.name, sa.valid_to
  FROM service_access sa
  JOIN service_role r  ON r.id = sa.role_id
  JOIN service s       ON s.id = r.service_id
  JOIN service_type st ON st.id = s.type_id
 WHERE sa.revoked_at IS NULL AND s.status = 1
   AND now() >= sa.valid_from AND now() < sa.valid_to;

COMMIT;
