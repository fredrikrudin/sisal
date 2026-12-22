-- Documentation: card_zones.md
-- CENTRAL database: letters and colours for the zones printed on ID cards (PostgreSQL 15+)
-- Run after issued_cards.sql, as the owner of the tables.
BEGIN;

CREATE TABLE card_zone (
  id         smallint PRIMARY KEY,
  letter     char(1)      NOT NULL UNIQUE CHECK (letter ~ '^[A-Z0-9]$'),
  name       varchar(100) NOT NULL,                -- internal only; never printed on the card
  fill       char(7)      NOT NULL UNIQUE CHECK (fill ~ '^#[0-9A-F]{6}$'),
  ink        char(7)      NOT NULL CHECK (ink IN ('#FFFFFF','#11181F')),
  sort_order smallint     NOT NULL UNIQUE,
  active     boolean      NOT NULL DEFAULT true
);

-- Several zones can share a letter. A zone without a letter is never printed.
ALTER TABLE zone ADD card_zone_id smallint REFERENCES card_zone(id);
ALTER TABLE zone ADD CONSTRAINT high_security_not_printed CHECK (NOT explicit_only OR card_zone_id IS NULL);

-- Short visits to a zone are not printed: the access must last at least this long
ALTER TABLE card_design ADD zone_min_days smallint NOT NULL DEFAULT 90 CHECK (zone_min_days BETWEEN 1 AND 730);

ALTER TABLE issued_card
  ADD site_id       bigint REFERENCES location(id),   -- the site shown on the card
  ADD printed_zones text;                             -- e.g. 'ABC', exactly as printed

-- The person's site: the nearest place of type "site" above their home location
CREATE FUNCTION home_site(p_person bigint) RETURNS bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN count(DISTINCT l.id) = 1 THEN min(l.id) END
    FROM person_location pl JOIN location_tree t ON t.descendant_id = pl.location_id
    JOIN location l ON l.id = t.ancestor_id JOIN location_type y ON y.id = l.type_id AND y.code = 'site'
   WHERE pl.person_id = p_person;
$$;

-- Letters for the zones a person really can open at the site, for long enough
CREATE FUNCTION zone_letters(p_person bigint, p_site bigint, p_from timestamptz, p_until timestamptz, p_min_days int)
RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE(string_agg(letter, '' ORDER BY sort_order), '') FROM (
    SELECT DISTINCT cz.letter::text AS letter, cz.sort_order
      FROM door_right d
      JOIN access_point ap  ON ap.id = d.access_point_id
      JOIN location_tree t  ON t.descendant_id = ap.to_location_id AND t.ancestor_id = p_site
      JOIN location_zone lz ON lz.location_id = ap.to_location_id
      JOIN zone z           ON z.id = lz.zone_id
      JOIN card_zone cz     ON cz.id = z.card_zone_id AND cz.active
     WHERE d.person_id = p_person AND d.valid_from <= p_from
       AND d.valid_to >= LEAST(p_until, p_from + make_interval(days => p_min_days))) x;
$$;

CREATE FUNCTION fill_card_zones() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF (NEW.site_id, NEW.printed_zones) IS DISTINCT FROM (OLD.site_id, OLD.printed_zones) THEN
      RAISE EXCEPTION 'A card cannot be rewritten; issue a new one'; END IF;
    RETURN NEW;
  END IF;
  NEW.site_id := COALESCE(NEW.site_id, home_site(NEW.person_id));
  IF NOT EXISTS (SELECT 1 FROM location l JOIN location_type y ON y.id = l.type_id
                  WHERE l.id = NEW.site_id AND y.code = 'site' AND l.status = 1) THEN
    RAISE EXCEPTION 'Choose which site the card is for'; END IF;
  -- always calculated, never typed in
  NEW.printed_zones := zone_letters(NEW.person_id, NEW.site_id, GREATEST(now(), NEW.valid_from), NEW.valid_to,
                                    (SELECT zone_min_days FROM card_design WHERE id = NEW.design_id));
  RETURN NEW;
END $$;
CREATE TRIGGER trg_zones BEFORE INSERT OR UPDATE ON issued_card FOR EACH ROW EXECUTE FUNCTION fill_card_zones();

-- order_card, now with the site. Leave p_site empty to use the person's own site.
DROP FUNCTION order_card(bigint,bigint,text,bigint,int,bigint,bytea,smallint,timestamptz,timestamptz);
CREATE FUNCTION order_card(p_id bigint, p_credential_id bigint, p_card_no text, p_person bigint, p_design int, p_photo bigint,
  p_printed_enc bytea, p_key_id smallint, p_valid_from timestamptz DEFAULT now(), p_valid_to timestamptz DEFAULT NULL,
  p_site bigint DEFAULT NULL)
RETURNS timestamptz LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_card_right('card', 'create', p_person); e timestamptz; ty smallint;
BEGIN
  SELECT credential_type_id INTO ty FROM card_design WHERE id = p_design AND active;
  IF ty IS NULL THEN RAISE EXCEPTION 'Unknown or inactive card design'; END IF;
  e := COALESCE(p_valid_to, card_end(p_person, p_design, p_valid_from));
  IF e IS NULL THEN RAISE EXCEPTION 'The person has no employment or assignment on that date'; END IF;
  INSERT INTO credential (id, public_ref, person_id, type_id, status, valid_to, alg_id, key_id)
  VALUES (p_credential_id, gen_random_uuid(), p_person, ty, 0, e, 1, p_key_id);
  INSERT INTO issued_card (id, card_no, person_id, credential_id, design_id, photo_id, printed_enc, key_id,
    valid_from, valid_to, printed_valid_to, ordered_by, site_id)
  VALUES (p_id, p_card_no, p_person, p_credential_id, p_design, p_photo, p_printed_enc, p_key_id,
    p_valid_from, e, ((e - interval '1 second') AT TIME ZONE 'Europe/Stockholm')::date, u, p_site);
  RETURN e;
END $$;

-- Everything the printing software needs, only for an approved card.
-- Name and role come encrypted; the application decrypts them.
CREATE FUNCTION card_print_data(p_card bigint) RETURNS jsonb LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; r jsonb;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card;
  PERFORM need_card_right('card', 'update', c.person_id);
  IF c.status <> 'approved' THEN RAISE EXCEPTION 'Only an approved card can be printed'; END IF;
  SELECT jsonb_build_object('design', d.code, 'version', d.version, 'layout', d.layout,
      'site', l.name, 'site_code', l.code, 'card_no', c.card_no, 'valid_to', c.printed_valid_to,
      'qr_ref', c.public_ref, 'photo_id', c.photo_id, 'text_enc', encode(c.printed_enc, 'base64'), 'key_id', c.key_id,
      'zones', (SELECT jsonb_agg(CASE WHEN strpos(c.printed_zones, z.letter) > 0
                  THEN jsonb_build_object('mark', z.letter, 'fill', z.fill, 'ink', z.ink)
                  ELSE jsonb_build_object('mark', '–', 'fill', '#FFFFFF', 'ink', '#6A747D') END ORDER BY z.sort_order)
                FROM card_zone z WHERE z.active OR strpos(c.printed_zones, z.letter) > 0))
    INTO r FROM card_design d, location l WHERE d.id = c.design_id AND l.id = c.site_id;
  RETURN r;
END $$;

-- Cards whose printed zones no longer match. "shows_too_much" should be replaced first.
CREATE FUNCTION cards_to_reprint() RETURNS TABLE (card_id bigint, card_no varchar, person_id bigint, printed text, now_correct text, shows_too_much boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT c.id, c.card_no, c.person_id, c.printed_zones, z.l, c.printed_zones ~ ('[^' || z.l || '-]')
    FROM issued_card c JOIN card_design d ON d.id = c.design_id
    CROSS JOIN LATERAL (SELECT zone_letters(c.person_id, c.site_id, now(), c.valid_to, d.zone_min_days) AS l) z
   WHERE c.status = 'active' AND now() < c.valid_to AND c.printed_zones <> z.l AND may_person('card', 'read', c.person_id)
   ORDER BY 6 DESC, c.id;
$$;

DO $$
BEGIN
  ALTER TABLE card_zone
    ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    ADD created_at timestamptz NOT NULL,
    ADD created_by bigint NOT NULL REFERENCES actor(id),
    ADD updated_at timestamptz,
    ADD updated_by bigint REFERENCES actor(id),
    ADD row_version int NOT NULL;
END $$;
CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE ON card_zone FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_history AFTER INSERT OR UPDATE ON card_zone FOR EACH ROW EXECUTE FUNCTION log_change();

REVOKE ALL ON card_zone FROM PUBLIC;
GRANT SELECT ON card_zone TO app_user;
REVOKE ALL ON FUNCTION home_site(bigint), zone_letters(bigint,bigint,timestamptz,timestamptz,int), card_print_data(bigint), cards_to_reprint(),
  order_card(bigint,bigint,text,bigint,int,bigint,bytea,smallint,timestamptz,timestamptz,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION card_print_data(bigint), cards_to_reprint(),
  order_card(bigint,bigint,text,bigint,int,bigint,bytea,smallint,timestamptz,timestamptz,bigint) TO app_admin;
COMMIT;

-- The five colours in the card design. Set app.actor_id first, and choose your own names:
--   INSERT INTO card_zone (id, letter, name, fill, ink, sort_order) VALUES
--     (1,'A','Common areas','#F7C600','#11181F',1), (2,'B','Offices','#7CC8F2','#11181F',2),
--     (3,'C','Operations','#1B7A48','#FFFFFF',3),   (4,'D','Technical','#B3246F','#FFFFFF',4),
--     (5,'E','Vehicles','#3B2A80','#FFFFFF',5);
--   UPDATE zone SET card_zone_id = 1 WHERE id = ...;
