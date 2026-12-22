-- Documentation: directory_links.md
-- Directory accounts on the person: Active Directory, Entra ID, other systems (PostgreSQL 13+)
-- Run after issuer_role.sql.
--
-- For matching and sync only. A link never signs anyone in; sign-in identities are person_identity
-- (holder_identities.sql), which carry assurance and proof. Values are stored in one canonical form
-- (the web app's sisal_web/directory_ids.py writes them so), and the checks below refuse anything else.
--   AD:    objectSid of a domain account (S-1-5-21-a-b-c-RID, RID >= 1000), optional objectGUID and domain.
--          The SID changes when the account moves domain; the objectGUID does not.
--   Entra: object ID (a GUID, random, so the key on its own) + tenant ID.
--   Other: a system name + the ID that system uses.
-- Tenant ID and AD domain are set on the organisation (own company and partners). A link leaves them NULL to
-- inherit, live: the effective value is COALESCE(link value, the person's organisation's value). The base schema
-- decides which organisation a person belongs to, so the web app resolves it (repo.org_directory()).
BEGIN;

ALTER TABLE organisation
  ADD entra_tenant_id uuid CHECK (entra_tenant_id <> '00000000-0000-0000-0000-000000000000'),
  ADD ad_domain varchar(253) CHECK (ad_domain = lower(ad_domain) AND ad_domain ~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$');

CREATE TABLE person_directory_link (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person_id    bigint       NOT NULL REFERENCES person(id),
  kind         varchar(5)   NOT NULL CHECK (kind IN ('ad','entra','other')),
  ad_sid       varchar(100) CHECK (ad_sid ~ '^S-1-5-21-[0-9]{1,10}-[0-9]{1,10}-[0-9]{1,10}-[0-9]{4,10}$'),
  ad_guid      uuid,
  ad_domain    varchar(253) CHECK (ad_domain = lower(ad_domain)),          -- NULL = the organisation's
  tenant_id    uuid,                                                       -- NULL = the organisation's
  object_id    uuid,
  system_name  varchar(50)  CHECK (system_name ~ '^[A-Za-z0-9][A-Za-z0-9 ._-]{1,49}$'),
  external_id  varchar(200) CHECK (external_id = btrim(external_id) AND external_id <> '' AND external_id !~ '[[:cntrl:]]'),
  CHECK (CASE kind
    WHEN 'ad'    THEN ad_sid IS NOT NULL AND tenant_id IS NULL AND object_id IS NULL AND system_name IS NULL AND external_id IS NULL
    WHEN 'entra' THEN object_id IS NOT NULL AND ad_sid IS NULL AND ad_guid IS NULL AND ad_domain IS NULL
                      AND system_name IS NULL AND external_id IS NULL
                      AND tenant_id IS DISTINCT FROM '00000000-0000-0000-0000-000000000000' AND object_id <> '00000000-0000-0000-0000-000000000000'
    ELSE system_name IS NOT NULL AND external_id IS NOT NULL AND ad_sid IS NULL AND ad_guid IS NULL AND ad_domain IS NULL
         AND tenant_id IS NULL AND object_id IS NULL
  END)
);
-- One directory account belongs to one person only
CREATE UNIQUE INDEX ux_link_ad_sid  ON person_directory_link (ad_sid) WHERE kind = 'ad';
CREATE UNIQUE INDEX ux_link_ad_guid ON person_directory_link (ad_guid) WHERE kind = 'ad' AND ad_guid IS NOT NULL;
CREATE UNIQUE INDEX ux_link_entra   ON person_directory_link (object_id) WHERE kind = 'entra';
CREATE UNIQUE INDEX ux_link_other   ON person_directory_link (lower(system_name), external_id) WHERE kind = 'other';
CREATE INDEX ix_link_person ON person_directory_link (person_id);

-- A link cannot be moved to another person: remove it and add a new one
CREATE FUNCTION check_directory_link() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.person_id <> OLD.person_id THEN RAISE EXCEPTION 'A directory link cannot be moved to another person'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE UPDATE ON person_directory_link FOR EACH ROW EXECUTE FUNCTION check_directory_link();

DO $$
BEGIN
  ALTER TABLE person_directory_link
    ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    ADD created_at timestamptz NOT NULL,
    ADD created_by bigint NOT NULL REFERENCES actor(id),
    ADD updated_at timestamptz,
    ADD updated_by bigint REFERENCES actor(id),
    ADD row_version int NOT NULL;
  CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE ON person_directory_link FOR EACH ROW EXECUTE FUNCTION stamp_row();
  CREATE TRIGGER trg_history AFTER INSERT OR UPDATE ON person_directory_link FOR EACH ROW EXECUTE FUNCTION log_change();
END $$;

-- Links are really deleted, so the history must keep what was removed (log_change() covers insert and update only)
CREATE FUNCTION log_link_removed() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  INSERT INTO change_history (table_name, row_ref, operation, changed_fields, old_values, new_values, actor_ref)
  SELECT TG_TABLE_NAME, OLD.public_ref, TG_OP, ARRAY(SELECT jsonb_object_keys(to_jsonb(OLD))), to_jsonb(OLD), '{}', a.public_ref
    FROM actor a WHERE a.id = current_setting('app.actor_id')::bigint;
  IF NOT FOUND THEN RAISE EXCEPTION 'Unknown actor'; END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_removed AFTER DELETE ON person_directory_link FOR EACH ROW EXECUTE FUNCTION log_link_removed();

-- Links belong to the 'identity' data class, like the personnummer. Issuers have no right to that class.
ALTER TABLE person_directory_link ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read   ON person_directory_link FOR SELECT TO app_admin USING (may_person('identity','read',person_id));
CREATE POLICY p_add    ON person_directory_link FOR INSERT TO app_admin WITH CHECK (may_person('identity','create',person_id));
CREATE POLICY p_remove ON person_directory_link FOR DELETE TO app_admin USING (may_person('identity','update',person_id));
REVOKE ALL ON person_directory_link FROM PUBLIC;
GRANT SELECT, INSERT, DELETE ON person_directory_link TO app_admin;
GRANT UPDATE (entra_tenant_id, ad_domain) ON organisation TO app_admin;     -- setup right is checked by the app

COMMIT;
