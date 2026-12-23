-- Documentation: base_schema.md
-- TESTS ONLY: the least that the scripts in db/ need below them (PostgreSQL 15+). Not the real base schema, and never for a
-- database that is used: it has no encryption rules, no access rules and hardly any checks.
BEGIN;

CREATE TABLE person (
  id        bigint PRIMARY KEY,
  public_id uuid   NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  name_enc  bytea,
  pnr_enc   bytea,
  pnr_bidx  bytea  UNIQUE,
  key_id    smallint
);
CREATE TABLE actor (
  id        bigint   PRIMARY KEY,
  kind      smallint NOT NULL,
  person_id bigint   REFERENCES person(id),
  name      varchar(100)
);
CREATE TABLE organisation (id bigint PRIMARY KEY);
CREATE TABLE employment (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person_id  bigint REFERENCES person(id),
  manager_id bigint,
  valid_from date,
  valid_to   date
);
CREATE TABLE external_assignment (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person_id  bigint REFERENCES person(id),
  sponsor_id bigint,
  status     smallint,
  valid_from timestamptz,
  valid_to   timestamptz
);
CREATE TABLE credential_type (id smallint PRIMARY KEY);
CREATE TABLE credential (
  id          bigint   PRIMARY KEY,
  public_ref  uuid     UNIQUE,
  person_id   bigint   REFERENCES person(id),
  type_id     smallint REFERENCES credential_type(id),
  status      smallint,
  valid_to    timestamptz,
  alg_id      smallint,
  key_id      smallint,
  public_data bytea
);
CREATE TABLE zone (id int PRIMARY KEY, name varchar(100));
CREATE TABLE access_right (
  person_id     bigint REFERENCES person(id),
  zone_id       int    REFERENCES zone(id),
  valid_from    timestamptz,
  valid_to      timestamptz,
  approved_by   bigint REFERENCES actor(id),
  revoked_at    timestamptz,
  revoke_reason varchar(200),
  PRIMARY KEY (person_id, zone_id, valid_from)
);
CREATE TABLE approval_rule (
  id            bigint PRIMARY KEY,
  zone_id       int,
  action_code   varchar(30),
  approver_role varchar(30) NOT NULL,
  CHECK ((zone_id IS NULL) <> (action_code IS NULL))
);
CREATE TABLE approval_request  (id bigint PRIMARY KEY, rule_id bigint REFERENCES approval_rule(id), person_id bigint, status smallint, valid_to timestamptz);
CREATE TABLE approval_decision (request_id bigint, approver_id bigint, decision smallint);
CREATE TABLE person_check      (person_id bigint);
CREATE TABLE person_clearance  (person_id bigint);
CREATE TABLE partner_agreement (id bigint PRIMARY KEY);

-- Fills in the common columns from the setting app.actor_id
CREATE FUNCTION stamp_row() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.created_at := now(); NEW.created_by := current_setting('app.actor_id')::bigint; NEW.row_version := 1;
    NEW.updated_at := NULL;  NEW.updated_by := NULL;
  ELSE
    NEW.created_at := OLD.created_at; NEW.created_by := OLD.created_by; NEW.row_version := OLD.row_version + 1;
    NEW.updated_at := now();          NEW.updated_by := current_setting('app.actor_id')::bigint;
  END IF;
  RETURN NEW;
END $$;

DO $$
DECLARE t text;
BEGIN
  -- These only need to exist
  FOREACH t IN ARRAY ARRAY['external_type','zone_requirement','vehicle','vehicle_driver','vehicle_access','clearance_level','check_type',
      'level_check','zone_clearance','verification_method','verification_rule','partner_key','partner_trust','partner_zone'] LOOP
    EXECUTE format('CREATE TABLE %I (id bigint)', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['person','employment','external_assignment','credential','zone','access_right'] LOOP
    EXECUTE format('ALTER TABLE %I ADD created_at timestamptz, ADD created_by bigint, ADD updated_at timestamptz, ADD updated_by bigint, ADD row_version int', t);
    EXECUTE format('CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION stamp_row()', t);
  END LOOP;
END $$;

INSERT INTO actor (id, kind, name) VALUES (1, 1, 'setup');
COMMIT;
