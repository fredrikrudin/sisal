-- Documentation: id06_data.md
-- Stored ID06 information. For reference only: nothing here gives access.
-- Replaces external_cards_id06.sql. Run after holder_identities.sql (PostgreSQL 13+).
BEGIN;

CREATE TABLE id06_card (
  id                bigint PRIMARY KEY,
  person_id         bigint      NOT NULL REFERENCES person(id),
  org_id            bigint      NOT NULL REFERENCES organisation(id), -- employer on the card
  card_no_enc       bytea       NOT NULL,              -- encrypted, can be shown to authorised staff
  card_no_bidx      bytea       NOT NULL UNIQUE,       -- HMAC, for exact search
  key_id            smallint    NOT NULL,
  valid_to          date        NOT NULL,
  status            varchar(8)  NOT NULL DEFAULT 'unknown'
                    CHECK (status IN ('unknown','active','inactive')),
  status_checked_at timestamptz,
  source            varchar(10) NOT NULL CHECK (source IN ('manual','card_read','supplier')),
  delete_after      date        NOT NULL,              -- retention time (GDPR)
  CHECK (status = 'unknown' OR status_checked_at IS NOT NULL)
);
CREATE INDEX ix_id06_card_person ON id06_card (person_id);

-- Training belongs to the person, so it stays when the card is replaced
CREATE TABLE id06_training (
  id           bigint PRIMARY KEY,
  person_id    bigint       NOT NULL REFERENCES person(id),
  course_code  varchar(50)  NOT NULL,
  course_name  varchar(200) NOT NULL,
  provider     varchar(200),
  completed_on date         NOT NULL,
  valid_to     date,                                   -- empty = no end date
  source       varchar(10)  NOT NULL CHECK (source IN ('manual','card_read','supplier')),
  verified_at  timestamptz,                            -- empty = only stated, not checked
  delete_after date         NOT NULL,
  UNIQUE (person_id, course_code, completed_on),
  CHECK (valid_to >= completed_on)
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['id06_card','id06_training'] LOOP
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

-- What has expired or expires within 30 days
CREATE VIEW id06_expiring AS
SELECT person_id, 'card' AS kind, NULL::varchar AS course_name, valid_to
  FROM id06_card WHERE status <> 'inactive' AND valid_to <= current_date + 30
UNION ALL
SELECT person_id, 'training', course_name, valid_to
  FROM id06_training WHERE valid_to <= current_date + 30;

COMMIT;
