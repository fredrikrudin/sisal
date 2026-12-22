-- Documentation: zone_map.md
-- CENTRAL database: the map colour + letter/number -> zone -> areas and doors (PostgreSQL 15+)
-- Run after cards_to_doors.sql, as the owner of the tables.
--
--   card_zone (A, yellow)  1 --- many  zone (Lobby, Canteen)  1 --- many  location and access_point
--
-- A letter or number means the same thing at every site. Colours and letters are unique in card_zone.
BEGIN;
INSERT INTO data_class VALUES ('zones','The map between colours, letters and zones');

-- Every place at a site with its colour and letter. Only the highest place of each area is listed.
CREATE FUNCTION zone_map(p_site bigint)
RETURNS TABLE (letter text, fill text, ink text, meaning text, zone_id int, zone_name text, area text, environment text, doors bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_at('zones', 'read', p_site) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  RETURN QUERY
  SELECT cz.letter::text, cz.fill::text, cz.ink::text, cz.name::text, z.id, z.name::text, l.name::text, l.environment::text,
         (SELECT count(*) FROM access_point ap JOIN location_tree d ON d.descendant_id = ap.to_location_id AND d.ancestor_id = l.id
            JOIN location_zone dz ON dz.location_id = ap.to_location_id AND dz.zone_id = z.id WHERE ap.status = 1)
    FROM location_tree t
    JOIN location l       ON l.id = t.descendant_id AND l.status = 1
    JOIN location_zone lz ON lz.location_id = l.id
    JOIN zone z           ON z.id = lz.zone_id
    LEFT JOIN location_zone pz ON pz.location_id = l.parent_id AND l.id <> p_site
    LEFT JOIN card_zone cz ON cz.id = z.card_zone_id
   WHERE t.ancestor_id = p_site AND pz.zone_id IS DISTINCT FROM lz.zone_id
     AND NOT z.explicit_only                                        -- high security is never on the map
   ORDER BY cz.sort_order NULLS LAST, z.name, l.name;
END $$;

-- What the sign at a door should show. Empty letter = no sign.
CREATE FUNCTION door_signs(p_site bigint)
RETURNS TABLE (access_point_id bigint, door text, letter text, fill text, ink text, mfa boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_at('zones', 'read', p_site) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  RETURN QUERY
  SELECT ap.id, ap.name::text, cz.letter::text, cz.fill::text, cz.ink::text, z.min_factors > 1
    FROM access_point ap
    JOIN location_tree t  ON t.descendant_id = ap.to_location_id AND t.ancestor_id = p_site
    JOIN location_zone lz ON lz.location_id = ap.to_location_id
    JOIN zone z           ON z.id = lz.zone_id AND NOT z.explicit_only
    LEFT JOIN card_zone cz ON cz.id = z.card_zone_id
   WHERE ap.status = 1 ORDER BY cz.sort_order NULLS LAST, ap.name;
END $$;

-- What is missing or strange in the map
CREATE FUNCTION zone_map_problems() RETURNS TABLE (problem text, detail text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_everywhere('zones', 'read') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  RETURN QUERY
  SELECT 'zone without letter', z.name::text FROM zone z WHERE z.card_zone_id IS NULL AND NOT z.explicit_only
  UNION ALL
  SELECT 'letter not used', cz.letter::text FROM card_zone cz WHERE cz.active AND NOT EXISTS (SELECT 1 FROM zone z WHERE z.card_zone_id = cz.id)
  UNION ALL
  SELECT 'zone uses an inactive letter', z.name || ': ' || cz.letter FROM zone z JOIN card_zone cz ON cz.id = z.card_zone_id AND NOT cz.active
  UNION ALL
  SELECT 'place without any zone', l.name::text FROM location l WHERE l.status = 1 AND l.parent_id IS NOT NULL
     AND NOT EXISTS (SELECT 1 FROM location_zone lz WHERE lz.location_id = l.id)
  ORDER BY 1, 2;
END $$;

-- Change which letter a zone has. First call with p_confirm = false to see how many cards become wrong.
CREATE FUNCTION set_zone_letter(p_zone int, p_letter text, p_confirm boolean DEFAULT false)
RETURNS TABLE (cards_wrong_before bigint, cards_wrong_after bigint, saved boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE z zone; cz card_zone; a bigint; b bigint;
BEGIN
  IF NOT may_everywhere('zones', 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  SELECT * INTO z FROM zone WHERE id = p_zone FOR UPDATE;
  IF z.id IS NULL THEN RAISE EXCEPTION 'Unknown zone'; END IF;
  IF p_letter IS NOT NULL THEN
    IF z.explicit_only THEN RAISE EXCEPTION 'A high-security zone cannot have a letter'; END IF;
    SELECT * INTO cz FROM card_zone WHERE card_zone.letter = upper(p_letter) AND active;
    IF cz.id IS NULL THEN RAISE EXCEPTION 'Unknown or inactive letter'; END IF;
  END IF;
  SELECT count(*) INTO a FROM wrong_cards();
  BEGIN
    UPDATE zone SET card_zone_id = cz.id WHERE id = p_zone;
    SELECT count(*) INTO b FROM wrong_cards();
    IF NOT p_confirm THEN RAISE EXCEPTION USING ERRCODE = 'ZZ001'; END IF;   -- undoes the trial change
  EXCEPTION WHEN SQLSTATE 'ZZ001' THEN NULL;
  END;
  RETURN QUERY SELECT a, b, p_confirm;
END $$;

CREATE FUNCTION wrong_cards() RETURNS SETOF bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT c.id FROM issued_card c JOIN card_design d ON d.id = c.design_id
   WHERE c.status = 'active' AND now() < c.valid_to
     AND c.printed_zones <> zone_letters(c.person_id, c.site_id, now(), c.valid_to, d.zone_min_days);
$$;

-- A letter or colour that is printed on cards in use cannot be changed; make a new one instead
CREATE FUNCTION protect_card_zone() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF (NEW.letter, NEW.fill, NEW.ink) IS DISTINCT FROM (OLD.letter, OLD.fill, OLD.ink) AND EXISTS (
     SELECT 1 FROM issued_card WHERE status <> 'ended' AND strpos(printed_zones, OLD.letter) > 0) THEN
    RAISE EXCEPTION 'The letter % is printed on cards in use', OLD.letter; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_protect BEFORE UPDATE ON card_zone FOR EACH ROW EXECUTE FUNCTION protect_card_zone();

REVOKE ALL ON FUNCTION zone_map(bigint), door_signs(bigint), zone_map_problems(), set_zone_letter(int,text,boolean), wrong_cards() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION zone_map(bigint), door_signs(bigint), zone_map_problems(), set_zone_letter(int,text,boolean) TO app_admin;
COMMIT;
