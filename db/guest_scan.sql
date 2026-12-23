-- Documentation: guest_scan.md
-- CENTRAL database: check guests in by scanning their ticket, and out by scanning their card (PostgreSQL 15+)
-- Run after security_log.sql, as the owner of the tables.
BEGIN;
ALTER TABLE guest_policy ADD guest_scan boolean NOT NULL DEFAULT false;      -- off until an admin turns it on
GRANT UPDATE (guest_scan) ON guest_policy TO app_admin;

-- The visit behind a scanned ticket. It only finds the visit: guest_arrived() still decides whether the guest gets a card.
-- An unknown ticket and one from another site give the same error, so other sites' guests stay unknown.
CREATE FUNCTION scan_guest_ticket(p_code text) RETURNS bigint LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v bigint;
BEGIN
  IF NOT COALESCE((SELECT guest_scan FROM guest_policy), false) THEN
    RAISE EXCEPTION 'Checking guests in and out by scan is turned off'; END IF;
  SELECT id INTO v FROM guest_visit WHERE code = upper(p_code) AND may_guest('read', location_id);
  IF NOT FOUND THEN RAISE EXCEPTION 'No visit with this ticket at your site'; END IF;
  RETURN v;
END $$;

-- The visit to end when a guest's card is scanned. Empty = not a guest's card in use, the guest is already checked out,
-- the setting is off, or the card belongs to another site. check_out_guest() ends the visit.
CREATE FUNCTION visit_to_check_out(p_qr text) RETURNS bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT v.id FROM issued_card c JOIN guest_visit v ON v.id = c.visit_id
   WHERE c.qr_ref = upper(p_qr) AND v.ended_at IS NULL
     AND (c.status = 'active' OR c.end_reason = 'expired' AND c.handed_over_at IS NOT NULL)      -- an overdue guest still has the card
     AND (SELECT guest_scan FROM guest_policy) AND may_guest('read', v.location_id);
$$;

REVOKE ALL ON FUNCTION scan_guest_ticket(text), visit_to_check_out(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION scan_guest_ticket(text), visit_to_check_out(text) TO app_admin;
COMMIT;
