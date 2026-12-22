-- Documentation: security_reports.md
-- Issuer notes, security reports and held cards (PostgreSQL 13+). Run after directory_links.sql.
-- At the desk an issuer can add a note to a card order, report something suspicious, and hold the card.
-- A held card cannot be approved by an issuer or by the one who held it; a full admin releases it,
-- whatever the second-approver setting says. The holder never sees the note or the report.
BEGIN;

ALTER TABLE issued_card
  ADD issuer_note varchar(1000) CHECK (issuer_note IS NULL OR length(btrim(issuer_note)) >= 1),
  ADD held boolean NOT NULL DEFAULT false,
  ADD held_by bigint REFERENCES person(id),
  ADD CHECK (NOT held OR (held_by IS NOT NULL AND length(btrim(issuer_note)) >= 10));

CREATE TABLE security_report (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  card_id     bigint        NOT NULL REFERENCES issued_card(id),
  person_id   bigint        NOT NULL REFERENCES person(id),
  raised_by   bigint        NOT NULL REFERENCES person(id),
  note        varchar(1000) NOT NULL CHECK (length(btrim(note)) >= 10),
  status      varchar(6)    NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  closed_by   bigint        REFERENCES person(id),
  closed_at   timestamptz,
  outcome     varchar(1000),
  CHECK ((status = 'open' AND closed_by IS NULL AND outcome IS NULL)
      OR (status = 'closed' AND closed_by IS NOT NULL AND closed_at IS NOT NULL AND length(btrim(outcome)) >= 10)),
  CHECK (closed_by IS DISTINCT FROM raised_by)          -- the one who raised it cannot close it
);
CREATE INDEX ix_report_open ON security_report (status) WHERE status = 'open';

DO $$
BEGIN
  ALTER TABLE security_report
    ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    ADD created_at timestamptz NOT NULL,
    ADD created_by bigint NOT NULL REFERENCES actor(id),
    ADD updated_at timestamptz,
    ADD updated_by bigint REFERENCES actor(id),
    ADD row_version int NOT NULL;
  CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE ON security_report FOR EACH ROW EXECUTE FUNCTION stamp_row();
  CREATE TRIGGER trg_history AFTER INSERT OR UPDATE ON security_report FOR EACH ROW EXECUTE FUNCTION log_change();
END $$;

-- A held card leaves 'ordered' only through an admin who did not hold it (issuers have admin_role 'issuer')
CREATE FUNCTION check_held_card() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.held AND NEW.status <> 'ordered' AND NEW.status <> 'ended' THEN
    IF NEW.held THEN RAISE EXCEPTION 'The card is held until an admin approves it'; END IF;
    IF NEW.approved_by IS NULL OR NEW.approved_by = OLD.held_by THEN
      RAISE EXCEPTION 'A held card must be approved by an admin other than the one who held it';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_held BEFORE UPDATE ON issued_card FOR EACH ROW EXECUTE FUNCTION check_held_card();

REVOKE ALL ON security_report FROM PUBLIC;
GRANT SELECT, INSERT ON security_report TO app_admin;
GRANT UPDATE (status, closed_by, closed_at, outcome) ON security_report TO app_admin;

COMMIT;
