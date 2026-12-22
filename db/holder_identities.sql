-- Documentation: holder_identities.md
-- Linked identities (Entra ID, BankID ...) and Verifiable Credentials (PostgreSQL 13+)
-- Run after roles_approval_cost.sql.
BEGIN;

-- Keep every encrypted value and blind index out of the history, also in future tables
CREATE OR REPLACE FUNCTION log_change() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  o jsonb;
  n jsonb := to_jsonb(NEW);
  f text[];
  secret text[];
BEGIN
  IF TG_OP = 'UPDATE' THEN o := to_jsonb(OLD); END IF;
  SELECT COALESCE(array_agg(k), '{}') INTO secret FROM jsonb_object_keys(n) k
   WHERE k LIKE '%\_enc' OR k LIKE '%\_bidx' OR k = 'public_data';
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

------------------------------------------------------------ Linked identities
CREATE TABLE identity_provider (
  id            smallint PRIMARY KEY,
  code          varchar(30)  NOT NULL UNIQUE,      -- 'entra', 'bankid', 'eudi-wallet' ...
  protocol      varchar(12)  NOT NULL
                CHECK (protocol IN ('oidc','saml','bankid','openid4vp','manual')),
  issuer        varchar(300) NOT NULL UNIQUE,      -- exact issuer or tenant; never "any"
  max_assurance smallint     NOT NULL CHECK (max_assurance BETWEEN 1 AND 4),
  can_enrol     boolean      NOT NULL DEFAULT false, -- good enough to prove who someone is
  can_login     boolean      NOT NULL DEFAULT false,
  agreement_id  bigint,                            -- set for a partner's provider
  enabled       boolean      NOT NULL DEFAULT true
);

CREATE TABLE person_identity (
  id           bigint PRIMARY KEY,
  person_id    bigint      NOT NULL REFERENCES person(id),
  provider_id  smallint    NOT NULL REFERENCES identity_provider(id),
  subject_bidx bytea       NOT NULL,               -- HMAC of the provider's permanent ID
  subject_enc  bytea,                              -- encrypted, only if it must be read back
  key_id       smallint    NOT NULL,
  assurance    smallint    NOT NULL CHECK (assurance BETWEEN 1 AND 4),
  proof        varchar(12) NOT NULL
               CHECK (proof IN ('in_person','stronger_id','hr_sync','partner')),
  verified_at  timestamptz NOT NULL,
  valid_to     timestamptz,
  revoked_at   timestamptz
);
-- One external identity belongs to one person only
CREATE UNIQUE INDEX ux_identity_active ON person_identity (provider_id, subject_bidx)
  WHERE revoked_at IS NULL;
CREATE INDEX ix_identity_person ON person_identity (person_id);

CREATE FUNCTION check_identity() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p identity_provider;
BEGIN
  IF TG_OP = 'UPDATE' AND (NEW.person_id, NEW.provider_id) IS DISTINCT FROM (OLD.person_id, OLD.provider_id) THEN
    RAISE EXCEPTION 'An identity cannot be moved to another person';
  END IF;
  IF NEW.revoked_at IS NOT NULL THEN RETURN NEW; END IF;
  SELECT * INTO p FROM identity_provider WHERE id = NEW.provider_id;
  IF NOT p.enabled THEN RAISE EXCEPTION 'This identity provider is disabled'; END IF;
  IF NEW.assurance > p.max_assurance THEN
    RAISE EXCEPTION 'Assurance is higher than % allows', p.code;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON person_identity
  FOR EACH ROW EXECUTE FUNCTION check_identity();

-------------------------------------------------------- Verifiable Credentials
CREATE TABLE vc_type (
  id       smallint PRIMARY KEY,
  code     varchar(100) NOT NULL,                  -- vct or doctype
  format   varchar(12)  NOT NULL CHECK (format IN ('dc+sd-jwt','mso_mdoc','jwt_vc_json')),
  max_days int          NOT NULL CHECK (max_days > 0),
  UNIQUE (code, format)
);

CREATE TABLE vc_trusted_issuer (                   -- whose credentials we accept, for what
  id           bigint PRIMARY KEY,
  vc_type_id   smallint     NOT NULL REFERENCES vc_type(id),
  issuer       varchar(300) NOT NULL,
  agreement_id bigint,
  valid_to     timestamptz  NOT NULL,
  revoked_at   timestamptz,
  UNIQUE (vc_type_id, issuer)
);

CREATE TABLE issued_vc (                           -- credentials we put in someone's wallet
  id            bigint PRIMARY KEY,
  person_id     bigint       NOT NULL REFERENCES person(id),
  credential_id bigint       NOT NULL REFERENCES credential(id),
  vc_type_id    smallint     NOT NULL REFERENCES vc_type(id),
  holder_key    bytea        NOT NULL,             -- thumbprint; private key stays in the phone
  status_list   varchar(300) NOT NULL,
  status_index  int          NOT NULL CHECK (status_index >= 0),
  valid_from    timestamptz  NOT NULL,
  valid_to      timestamptz  NOT NULL,
  revoked_at    timestamptz,
  UNIQUE (status_list, status_index),
  CHECK (valid_to > valid_from)
);

CREATE FUNCTION check_issued_vc() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d int;
BEGIN
  SELECT max_days INTO d FROM vc_type WHERE id = NEW.vc_type_id;
  IF NEW.valid_to > NEW.valid_from + make_interval(days => d) THEN
    RAISE EXCEPTION 'This credential can be valid for at most % days', d;
  END IF;
  IF TG_OP = 'UPDATE' AND OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NULL THEN
    RAISE EXCEPTION 'A revoked credential cannot be reactivated';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON issued_vc
  FOR EACH ROW EXECUTE FUNCTION check_issued_vc();

CREATE TABLE vc_presentation (                     -- proof that something was shown and checked
  id           bigint PRIMARY KEY,
  nonce        bytea       NOT NULL UNIQUE,        -- stops an old answer from being replayed
  person_id    bigint      REFERENCES person(id),
  vc_type_id   smallint    REFERENCES vc_type(id),
  issuer_id    bigint      REFERENCES vc_trusted_issuer(id),
  claim_names  text[]      NOT NULL DEFAULT '{}',  -- which facts were asked for, not their values
  result       smallint    NOT NULL DEFAULT 1,     -- 1 waiting, 2 accepted, 3 rejected
  created_at   timestamptz NOT NULL DEFAULT now(),
  expires_at   timestamptz NOT NULL,
  completed_at timestamptz
);

CREATE FUNCTION check_presentation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.result <> 1 THEN RAISE EXCEPTION 'This presentation is already completed'; END IF;
  IF NEW.nonce <> OLD.nonce OR NEW.expires_at <> OLD.expires_at THEN
    RAISE EXCEPTION 'The challenge cannot be changed'; END IF;
  IF NEW.result = 2 THEN
    IF now() >= OLD.expires_at THEN RAISE EXCEPTION 'The presentation has expired'; END IF;
    IF NOT EXISTS (SELECT 1 FROM vc_trusted_issuer t
                    WHERE t.id = NEW.issuer_id AND t.vc_type_id = NEW.vc_type_id
                      AND t.revoked_at IS NULL AND now() < t.valid_to) THEN
      RAISE EXCEPTION 'The issuer is not trusted for this type'; END IF;
  END IF;
  NEW.completed_at := now();
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE UPDATE ON vc_presentation
  FOR EACH ROW EXECUTE FUNCTION check_presentation();

ALTER TABLE identity_provider ADD FOREIGN KEY (agreement_id) REFERENCES partner_agreement(id);
ALTER TABLE vc_trusted_issuer ADD FOREIGN KEY (agreement_id) REFERENCES partner_agreement(id);

-------------------------------- Same UUID, date, actor and history columns
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['identity_provider','person_identity','vc_type',
                           'vc_trusted_issuer','issued_vc'] LOOP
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

COMMIT;
