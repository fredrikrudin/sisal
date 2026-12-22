-- Documentation: keys_and_certificates.md
-- CENTRAL database: register of keys and certificates, instead of an HSM (PostgreSQL 15+)
-- Run after zone_map.sql, as the owner of the tables. Private keys are never stored here.
BEGIN;
INSERT INTO data_class VALUES ('keys','Register of keys and certificates');

CREATE TABLE crypto_key (
  id           smallint PRIMARY KEY,               -- the key_id used in every table with encrypted data
  purpose      varchar(16)  NOT NULL CHECK (purpose IN ('package-signing','data-keys','card-ca')),
  server       varchar(30)  NOT NULL,
  cert_der     bytea        NOT NULL,              -- public
  cert_sha256  bytea        NOT NULL UNIQUE,
  wrapped_key  bytea,                              -- data-keys only: the data key, encrypted with the certificate
  protection   varchar(8)   NOT NULL CHECK (protection IN ('file','tpm','token','hsm')), -- where the private key is
  valid_from   timestamptz  NOT NULL,
  valid_to     timestamptz  NOT NULL,
  status       varchar(8)   NOT NULL DEFAULT 'active' CHECK (status IN ('active','old','blocked')), -- old = decrypt/verify only
  CHECK (valid_to > valid_from),
  CHECK (cert_sha256 = sha256(cert_der)),
  CHECK ((purpose = 'data-keys') = (wrapped_key IS NOT NULL))
);
CREATE UNIQUE INDEX ux_key_active ON crypto_key (purpose, server) WHERE status = 'active';

CREATE FUNCTION protect_key() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF (NEW.id, NEW.purpose, NEW.server, NEW.cert_der, NEW.valid_from, NEW.valid_to) IS DISTINCT FROM
     (OLD.id, OLD.purpose, OLD.server, OLD.cert_der, OLD.valid_from, OLD.valid_to)
     OR NEW.wrapped_key IS DISTINCT FROM OLD.wrapped_key THEN
    RAISE EXCEPTION 'A key cannot be changed; register a new one'; END IF;
  IF OLD.status = 'blocked' AND NEW.status <> 'blocked' OR OLD.status = 'old' AND NEW.status = 'active' THEN
    RAISE EXCEPTION 'A key cannot be taken back into use'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_protect BEFORE UPDATE ON crypto_key FOR EACH ROW EXECUTE FUNCTION protect_key();

ALTER TABLE crypto_key
  ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  ADD created_at timestamptz NOT NULL,
  ADD created_by bigint NOT NULL REFERENCES actor(id),
  ADD updated_at timestamptz,
  ADD updated_by bigint REFERENCES actor(id),
  ADD row_version int NOT NULL;
CREATE TRIGGER trg_stamp   BEFORE INSERT OR UPDATE ON crypto_key FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_history AFTER  INSERT OR UPDATE ON crypto_key FOR EACH ROW EXECUTE FUNCTION log_change();

ALTER TABLE crypto_key ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON crypto_key FROM PUBLIC;
CREATE POLICY p_read ON crypto_key FOR SELECT TO app_admin USING (may_everywhere('keys','read'));
GRANT SELECT ON crypto_key TO app_admin;

-- Warns in time: renew before the last 60 days have passed
CREATE VIEW keys_to_renew WITH (security_invoker = true) AS
SELECT id, purpose, server, protection, valid_to FROM crypto_key WHERE status = 'active' AND valid_to < now() + interval '60 days';
GRANT SELECT ON keys_to_renew TO app_admin;
COMMIT;
