-- Documentation: card_scan.md
-- CENTRAL database: what the QR code on a card shows (PostgreSQL 15+)
-- Run after card_zones.sql, as the owner of the tables.
BEGIN;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_scan') THEN CREATE ROLE app_scan NOLOGIN; END IF;
END $$;

-- 96 random bits in a form that gives a small QR code. Not the card number, which is visible and easy to guess.
CREATE FUNCTION new_qr_ref() RETURNS char(24) LANGUAGE sql VOLATILE AS $$
  SELECT upper(left(encode(sha256(convert_to(gen_random_uuid()::text || gen_random_uuid()::text, 'UTF8')), 'hex'), 24));
$$;
ALTER TABLE issued_card ADD qr_ref char(24) NOT NULL UNIQUE DEFAULT new_qr_ref() CHECK (qr_ref ~ '^[0-9A-F]{24}$');

CREATE FUNCTION protect_qr() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.qr_ref <> OLD.qr_ref THEN RAISE EXCEPTION 'A card cannot be rewritten; issue a new one'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_qr BEFORE UPDATE ON issued_card FOR EACH ROW EXECUTE FUNCTION protect_qr();

CREATE TABLE card_scan (                              -- no IP address or other data about who scanned
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  card_id    bigint      REFERENCES issued_card(id),  -- empty = unknown code
  active     boolean     NOT NULL,
  scanned_at timestamptz NOT NULL DEFAULT now(),
  by_staff   bigint      REFERENCES person(id)
);
CREATE INDEX ix_scan ON card_scan (card_id, scanned_at);
ALTER TABLE card_scan ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON card_scan FROM PUBLIC;
CREATE POLICY p_read ON card_scan FOR SELECT TO app_admin USING (may_everywhere('log','read'));
GRANT SELECT ON card_scan TO app_admin;

-- For anyone who scans: active or not, card number and zones right now. Never name, photo or reason.
CREATE FUNCTION scan_card(p_qr text) RETURNS jsonb LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; ok boolean; now_letters text;
BEGIN
  SELECT * INTO c FROM issued_card WHERE qr_ref = upper(p_qr);
  ok := c.id IS NOT NULL AND card_result((SELECT public_ref FROM credential WHERE id = c.credential_id)) = 'ok';
  INSERT INTO card_scan (card_id, active) VALUES (c.id, ok);
  IF NOT ok THEN                                     -- the same shape for ended, blocked and unknown cards
    RETURN jsonb_build_object('active', false, 'card_no', c.card_no, 'checked_at', now()); END IF;
  now_letters := zone_letters(c.person_id, c.site_id, now(), c.valid_to, 0);
  RETURN jsonb_build_object('active', true, 'card_no', c.card_no, 'checked_at', now(),
    'zones', (SELECT jsonb_agg(CASE WHEN strpos(now_letters, z.letter) > 0
                THEN jsonb_build_object('mark', z.letter, 'fill', z.fill, 'ink', z.ink)
                ELSE jsonb_build_object('mark', '–', 'fill', '#FFFFFF', 'ink', '#6A747D') END ORDER BY z.sort_order)
              FROM card_zone z WHERE z.active),
    'differs_from_print', now_letters <> c.printed_zones);
END $$;

-- For staff with the right to see cards: also the photo and the reason
CREATE FUNCTION scan_card_staff(p_qr text) RETURNS jsonb LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; r text;
BEGIN
  SELECT * INTO c FROM issued_card WHERE qr_ref = upper(p_qr);
  IF c.id IS NULL OR NOT may_person('card', 'read', c.person_id) THEN RAISE EXCEPTION 'Not allowed or unknown card'; END IF;
  r := card_result((SELECT public_ref FROM credential WHERE id = c.credential_id));
  INSERT INTO card_scan (card_id, active, by_staff) VALUES (c.id, r = 'ok', me());
  RETURN jsonb_build_object('active', r = 'ok', 'reason', r, 'card_no', c.card_no, 'person_id', c.person_id, 'photo_id', c.photo_id,
    'valid_to', c.printed_valid_to, 'zones_now', zone_letters(c.person_id, c.site_id, now(), c.valid_to, 0), 'printed_zones', c.printed_zones);
END $$;

-- The printed code uses the new reference
DO $$
DECLARE d text := pg_get_functiondef('card_print_data(bigint)'::regprocedure);
BEGIN
  IF strpos(d, '''qr_ref'', c.public_ref') = 0 THEN RAISE EXCEPTION 'card_print_data has changed; update it by hand'; END IF;
  EXECUTE replace(d, '''qr_ref'', c.public_ref', '''qr_ref'', c.qr_ref');
END $$;

REVOKE ALL ON FUNCTION new_qr_ref(), scan_card(text), scan_card_staff(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION scan_card(text) TO app_scan;
GRANT EXECUTE ON FUNCTION scan_card_staff(text) TO app_admin;
COMMIT;
