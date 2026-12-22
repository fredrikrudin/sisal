-- Documentation: external_cards_id06.md
-- Cards issued by others, with ID06 as the first scheme (PostgreSQL 13+)
-- Run after holder_identities.sql.
BEGIN;

CREATE TABLE external_card_scheme (
  id               smallint PRIMARY KEY,
  code             varchar(30)  NOT NULL UNIQUE,         -- 'id06'
  name             varchar(100) NOT NULL,
  technology       varchar(12)  NOT NULL CHECK (technology IN ('piv','desfire','mdoc')),
  ca_sha256        bytea        NOT NULL CHECK (length(ca_sha256) = 32), -- the issuing CA we trust
  max_status_age   interval     NOT NULL CHECK (max_status_age > interval '0'),
  require_employer boolean      NOT NULL DEFAULT true,   -- company on card = company in assignment
  enabled          boolean      NOT NULL DEFAULT false   -- switched on once tested
);

-- Which key on the card counts as which credential type in the zone rules
CREATE TABLE external_card_slot (
  scheme_id          smallint   NOT NULL REFERENCES external_card_scheme(id),
  slot               varchar(4) NOT NULL,                -- PIV: '9E' card only, '9A' card + PIN
  uses_pin           boolean    NOT NULL,
  credential_type_id smallint   NOT NULL REFERENCES credential_type(id),
  PRIMARY KEY (scheme_id, slot)
);

CREATE TABLE external_card (
  id                bigint PRIMARY KEY,
  scheme_id         smallint    NOT NULL REFERENCES external_card_scheme(id),
  person_id         bigint      NOT NULL REFERENCES person(id),
  org_id            bigint      NOT NULL REFERENCES organisation(id),  -- employer on the card
  card_no_bidx      bytea       NOT NULL,                -- HMAC of the card number
  key_id            smallint    NOT NULL,
  valid_to          timestamptz NOT NULL,
  issuer_status     smallint    NOT NULL DEFAULT 0,      -- 0 unknown, 1 active, 2 inactive
  status_checked_at timestamptz,
  blocked_at        timestamptz,                         -- our own block
  UNIQUE (scheme_id, card_no_bidx),
  CHECK (issuer_status IN (0,1,2)),
  CHECK (issuer_status = 0 OR status_checked_at IS NOT NULL)
);
CREATE INDEX ix_ext_card_person ON external_card (person_id);

CREATE TABLE external_card_key (
  card_id     bigint     NOT NULL REFERENCES external_card(id),
  slot        varchar(4) NOT NULL,
  cert_sha256 bytea      NOT NULL UNIQUE CHECK (length(cert_sha256) = 32),
  PRIMARY KEY (card_id, slot)
);

CREATE FUNCTION protect_external_card() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.scheme_id, NEW.person_id, NEW.org_id, NEW.card_no_bidx) IS DISTINCT FROM
     (OLD.scheme_id, OLD.person_id, OLD.org_id, OLD.card_no_bidx) THEN
    RAISE EXCEPTION 'Register a new card instead of changing person, company or number';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_protect BEFORE UPDATE ON external_card
  FOR EACH ROW EXECUTE FUNCTION protect_external_card();

-- Call this only AFTER the reader has proved that the card holds the private key.
-- It says whether the card may be used, not whether the person may enter.
CREATE FUNCTION external_card_result(p_cert_sha256 bytea)
RETURNS TABLE (person_id bigint, credential_type_id smallint, result text)
LANGUAGE sql STABLE AS $$
  SELECT c.person_id, sl.credential_type_id,
    CASE
      WHEN NOT s.enabled                            THEN 'scheme_off'
      WHEN c.blocked_at IS NOT NULL                 THEN 'blocked'
      WHEN now() >= c.valid_to                      THEN 'expired'
      WHEN c.issuer_status <> 1                     THEN 'not_active'
      WHEN c.status_checked_at < now() - s.max_status_age
        OR c.status_checked_at > now() + interval '5 minutes' THEN 'status_too_old'
      WHEN o.status <> 1                            THEN 'company_blocked'
      WHEN s.require_employer AND NOT EXISTS (
        SELECT 1 FROM external_assignment a
         WHERE a.person_id = c.person_id AND a.origin_org_id = c.org_id AND a.status = 1
           AND now() >= a.valid_from AND now() < a.valid_to) THEN 'no_assignment'
      ELSE 'ok' END
    FROM external_card_key k
    JOIN external_card c        ON c.id = k.card_id
    JOIN external_card_scheme s ON s.id = c.scheme_id
    JOIN external_card_slot sl  ON sl.scheme_id = c.scheme_id AND sl.slot = k.slot
    JOIN organisation o         ON o.id = c.org_id
   WHERE k.cert_sha256 = p_cert_sha256;
$$;

-------------------------------- Same UUID, date, actor and history columns
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['external_card_scheme','external_card_slot',
                           'external_card','external_card_key'] LOOP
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

-- Example setup. Replace the CA fingerprint with the real one from ID06, and use free
-- credential_type ids. Set enabled = true only after testing with real cards.
--   SET LOCAL app.actor_id = '...';
--   INSERT INTO credential_type (id, code, factor, enabled)
--     VALUES (20,'id06_card',1,true), (21,'id06_card_pin',1,true);
--   INSERT INTO external_card_scheme (id, code, name, technology, ca_sha256, max_status_age)
--     VALUES (1,'id06','ID06','piv', '\x...', interval '24 hours');
--   INSERT INTO external_card_slot (scheme_id, slot, uses_pin, credential_type_id)
--     VALUES (1,'9E',false,20), (1,'9A',true,21);
