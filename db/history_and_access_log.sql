-- Documentation: history_and_access_log.md
-- History and access log, keyed by UUID (PostgreSQL 13 or later)
-- Run after the main schema and the stamp_row() script.
BEGIN;

-- 1. Every table gets a public UUID. person already had one, under another name.
ALTER TABLE person RENAME COLUMN public_id TO public_ref;
ALTER TABLE person ALTER COLUMN public_ref SET DEFAULT gen_random_uuid();
ALTER TABLE credential ALTER COLUMN public_ref SET DEFAULT gen_random_uuid();

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'actor','employment','external_assignment','external_type','organisation',
    'credential_type','zone','zone_requirement','access_right',
    'vehicle','vehicle_driver','vehicle_access',
    'approval_rule','approval_request',
    'clearance_level','check_type','level_check','person_check',
    'person_clearance','zone_clearance',
    'verification_method','verification_rule',
    'partner_agreement','partner_key','partner_trust','partner_zone']
  LOOP
    EXECUTE format('ALTER TABLE %I ADD public_ref uuid NOT NULL
      DEFAULT gen_random_uuid() UNIQUE', t);
  END LOOP;
END $$;

-- 2. Log tables and trigger functions
CREATE TABLE change_history (
  history_ref    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  table_name     varchar(63) NOT NULL,
  row_ref        uuid        NOT NULL,
  operation      varchar(6)  NOT NULL,
  changed_fields text[]      NOT NULL,
  old_values     jsonb,
  new_values     jsonb       NOT NULL,
  actor_ref      uuid        NOT NULL,
  changed_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_history_row ON change_history (row_ref, changed_at);

CREATE TABLE access_log (
  log_ref       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  access_ref    uuid        NOT NULL,
  person_ref    uuid        NOT NULL,
  zone_ref      uuid        NOT NULL,
  event         varchar(8)  NOT NULL
                CHECK (event IN ('granted','changed','revoked')),
  valid_from    timestamptz NOT NULL,
  valid_to      timestamptz NOT NULL,
  reason        varchar(200),
  actor_ref     uuid        NOT NULL,
  approver_ref  uuid,
  event_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_access_log_person ON access_log (person_ref, event_at);
CREATE INDEX ix_access_log_zone   ON access_log (zone_ref, event_at);

CREATE FUNCTION log_change() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  secret text[] := ARRAY['name_enc','pnr_enc','pnr_bidx','public_data'];
  o jsonb;
  n jsonb := to_jsonb(NEW);
  f text[];
BEGIN
  IF TG_OP = 'UPDATE' THEN o := to_jsonb(OLD); END IF;
  SELECT array_agg(e.key) INTO f FROM jsonb_each(n) e
   WHERE o IS NULL OR e.value IS DISTINCT FROM o -> e.key;
  IF f IS NULL THEN RETURN NULL; END IF;   -- nothing changed, nothing to log
  INSERT INTO change_history
    (table_name, row_ref, operation, changed_fields, old_values, new_values, actor_ref)
  SELECT TG_TABLE_NAME, NEW.public_ref, TG_OP, f, o - secret, n - secret, a.public_ref
    FROM actor a WHERE a.id = current_setting('app.actor_id')::bigint;
  IF NOT FOUND THEN RAISE EXCEPTION 'Unknown actor'; END IF;
  RETURN NULL;
END $$;

CREATE FUNCTION log_access() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE ev text := 'changed';
BEGIN
  IF TG_OP = 'INSERT' THEN ev := 'granted';
  ELSIF OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL THEN ev := 'revoked';
  END IF;
  INSERT INTO access_log (access_ref, person_ref, zone_ref, event,
    valid_from, valid_to, reason, actor_ref, approver_ref)
  SELECT NEW.public_ref, p.public_ref, z.public_ref, ev,
         NEW.valid_from, NEW.valid_to, NEW.revoke_reason, a.public_ref, ap.public_ref
    FROM person p
    JOIN zone z ON z.id = NEW.zone_id
    JOIN actor a ON a.id = current_setting('app.actor_id')::bigint
    LEFT JOIN actor ap ON ap.id = NEW.approved_by
   WHERE p.id = NEW.person_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Unknown actor'; END IF;
  RETURN NULL;
END $$;

-- 3. Triggers
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'person','employment','external_assignment','external_type','organisation',
    'credential','credential_type','zone','zone_requirement','access_right',
    'vehicle','vehicle_driver','vehicle_access',
    'approval_rule','approval_request',
    'clearance_level','check_type','level_check','person_check',
    'person_clearance','zone_clearance',
    'verification_method','verification_rule',
    'partner_agreement','partner_key','partner_trust','partner_zone']
  LOOP
    EXECUTE format('CREATE TRIGGER trg_history AFTER INSERT OR UPDATE
      ON %I FOR EACH ROW EXECUTE FUNCTION log_change()', t);
  END LOOP;
END $$;

CREATE TRIGGER trg_access AFTER INSERT OR UPDATE ON access_right
  FOR EACH ROW EXECUTE FUNCTION log_access();

-- 4. Logs can't be changed by ordinary users. The application role should not
--    own these tables, and only needs SELECT if it shows the logs.
REVOKE ALL ON change_history, access_log FROM PUBLIC;

COMMIT;
