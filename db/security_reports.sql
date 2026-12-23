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

-- A full admin for this person: may update cards there through a role other than issuer
CREATE FUNCTION is_full_admin_for(p_person bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM active_rights(my_account()) g
      JOIN data_role r        ON r.id = g.role_id AND r.code <> 'issuer'
      JOIN location_tree t    ON t.ancestor_id = g.location_id
      JOIN person_location pl ON pl.location_id = t.descendant_id AND pl.person_id = p_person
     WHERE EXISTS (SELECT 1 FROM data_role_permission p
                    WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                      AND p.class_code = 'card' AND p.action = 'update'));
$$;

-- What the person at the desk adds to their own order: a note, and if needed a report and a hold.
-- Call it in the same transaction as order_card(), so nobody can approve the card in between.
CREATE FUNCTION add_card_note(p_card bigint, p_note text, p_report boolean DEFAULT false, p_hold boolean DEFAULT false)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint; n text := btrim(COALESCE(p_note, '')); i bigint;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  u := need_card_right('card', 'create', c.person_id);       -- never your own card
  IF u <> c.ordered_by OR c.status <> 'ordered' THEN RAISE EXCEPTION 'Only for a card you have just ordered'; END IF;
  IF c.issuer_note IS NOT NULL THEN RAISE EXCEPTION 'The card already has a note'; END IF;
  IF length(n) < (CASE WHEN p_report OR p_hold THEN 10 ELSE 1 END) THEN
    RAISE EXCEPTION 'Write in the note what happened (at least 10 characters for a report or a hold)'; END IF;
  UPDATE issued_card SET issuer_note = n, held = COALESCE(p_hold, false), held_by = CASE WHEN p_hold THEN u END WHERE id = p_card;
  IF p_report THEN
    INSERT INTO security_report (card_id, person_id, raised_by, note) VALUES (p_card, c.person_id, u, n) RETURNING id INTO i;
  END IF;
  RETURN i;                                                  -- the report, or empty
END $$;

-- The note and the hold, for staff. Never for the holder, not even when the holder is an admin.
CREATE FUNCTION card_note(p_card bigint) RETURNS TABLE (issuer_note text, held boolean, held_by bigint) LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM need_card_right('card', 'read', (SELECT c.person_id FROM issued_card c WHERE c.id = p_card));
  RETURN QUERY SELECT c.issuer_note::text, c.held, c.held_by FROM issued_card c WHERE c.id = p_card;
END $$;

-- approve_card(), now also releasing a held card: only a full admin who did not hold it
CREATE OR REPLACE FUNCTION approve_card(p_card bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  u := need_card_right('card', 'update', c.person_id);       -- never your own card
  IF c.status <> 'ordered' THEN RAISE EXCEPTION 'Only an ordered card can be approved'; END IF;
  IF u = c.ordered_by AND needs_second('card_order') THEN RAISE EXCEPTION 'A second person must approve the card'; END IF;
  IF c.held AND (u = c.held_by OR NOT is_full_admin_for(c.person_id)) THEN
    RAISE EXCEPTION 'The card is held: an admin other than the one who held it must approve it'; END IF;
  UPDATE issued_card SET status = 'approved', approved_by = u, held = false WHERE id = p_card;    -- held_by stays, as a record
END $$;

-- end_card(), now with a rule for held cards. Without it an issuer could cancel a held card and order the same card again
-- without the hold.
CREATE OR REPLACE FUNCTION end_card(p_card bigint, p_reason text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  u := need_card_right('card', 'update', c.person_id);       -- never your own card
  IF c.status = 'active' AND (p_reason IN ('lost','stolen','damaged','returned')) IS NOT TRUE THEN
    RAISE EXCEPTION 'A card in use is stopped as lost, stolen, damaged or returned'; END IF;
  IF c.status IN ('ordered','approved','produced') AND p_reason IS DISTINCT FROM 'cancelled' THEN
    RAISE EXCEPTION 'A card that is not handed over can only be cancelled'; END IF;
  IF c.held AND c.status <> 'ended' AND (u = c.held_by OR NOT is_full_admin_for(c.person_id)) THEN
    RAISE EXCEPTION 'The card is held: an admin other than the one who held it must decide'; END IF;
  UPDATE issued_card SET status = 'ended', ended_at = now(), end_reason = p_reason WHERE id = p_card AND status <> 'ended';
  IF NOT FOUND THEN RAISE EXCEPTION 'The card has already ended'; END IF;
END $$;

-- Reports: the one who raised it, and full admins for the person. Never the person it is about.
ALTER TABLE security_report ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON security_report FOR SELECT TO app_admin
  USING (person_id <> me() AND (raised_by = me() OR is_full_admin_for(person_id)));
CREATE POLICY p_close ON security_report FOR UPDATE TO app_admin
  USING (status = 'open' AND person_id <> me() AND is_full_admin_for(person_id))
  WITH CHECK (status = 'closed' AND closed_by = me());
REVOKE ALL ON security_report FROM PUBLIC;
GRANT SELECT ON security_report TO app_admin;                -- raised only through add_card_note()
GRANT UPDATE (status, closed_by, closed_at, outcome) ON security_report TO app_admin;

-- Every column of issued_card except the note and the hold. A new column added later needs its own GRANT.
REVOKE SELECT ON issued_card FROM app_user;
DO $$
BEGIN
  EXECUTE (SELECT format('GRANT SELECT (%s) ON issued_card TO app_user', string_agg(quote_ident(attname), ', '))
             FROM pg_attribute WHERE attrelid = 'issued_card'::regclass AND attnum > 0
              AND NOT attisdropped AND attname NOT IN ('issuer_note','held','held_by'));
END $$;

REVOKE ALL ON FUNCTION is_full_admin_for(bigint), add_card_note(bigint,text,boolean,boolean), card_note(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION is_full_admin_for(bigint), add_card_note(bigint,text,boolean,boolean), card_note(bigint) TO app_admin;

COMMIT;
