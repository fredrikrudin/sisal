-- Documentation: guests.md
-- CENTRAL database: guests, their visits, temporary cards and vehicles, and e-mail per site (PostgreSQL 15+)
-- Run after driver_permit.sql, as the owner of the tables. Set app.actor_id first: the settings rows are stamped.
--
-- A guest is a person without employment or assignment. A visit says who they visit, how to reach that person
-- and for how long. The card and all access belong to the visit and end with it. The person visited (the host)
-- can register the guest before they come, or acknowledge the card afterwards.
BEGIN;
INSERT INTO data_class VALUES ('guest','Guests, whom they visit, and their vehicles');
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_api') THEN CREATE ROLE app_api NOLOGIN; END IF;
END $$;

------------------------------------------------------------------- Settings
CREATE TABLE guest_policy (                           -- exactly one row
  id              boolean  PRIMARY KEY DEFAULT true CHECK (id),
  issuer_guests   boolean  NOT NULL DEFAULT true,     -- issuers may register guests at their site
  host_preregister boolean NOT NULL DEFAULT true,     -- employees may register their own guests in advance
  max_days        smallint NOT NULL DEFAULT 30 CHECK (max_days BETWEEN 1 AND 365)
);

ALTER TABLE zone
  ADD guest_default boolean NOT NULL DEFAULT false,   -- every pre-registered guest gets it, e.g. Common areas
  ADD is_parking    boolean NOT NULL DEFAULT false,   -- needs a number plate, which is printed on the card
  ADD CONSTRAINT high_security_not_for_guests CHECK (NOT explicit_only OR NOT (guest_default OR is_parking));

-------------------------------------------------------------------- Visits
CREATE TABLE guest_visit (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person_id       bigint      NOT NULL REFERENCES person(id),     -- the guest
  location_id     bigint      NOT NULL REFERENCES location(id),   -- the site
  company_enc     bytea,                              -- where the guest comes from
  host_person_id  bigint      REFERENCES person(id),  -- empty when the host is only written down
  host_name_enc   bytea       NOT NULL,
  host_phone_enc  bytea       NOT NULL,
  host_email_enc  bytea,
  guest_phone_enc bytea       NOT NULL,
  guest_email_enc bytea,
  plate_enc       bytea,                              -- the car, when the guest needs parking
  plate_bidx      bytea,                              -- to find a visit by number plate
  key_id          smallint    NOT NULL,
  code            char(9)     NOT NULL UNIQUE CHECK (code ~ '^[2-9A-HJ-NP-Z]{4}-[2-9A-HJ-NP-Z]{4}$'),  -- on the ticket; opens nothing
  first_day       date        NOT NULL,
  ends            timestamptz NOT NULL,               -- midnight after the last day, local time
  registered_by   bigint      NOT NULL REFERENCES person(id),
  preregistered   boolean     NOT NULL DEFAULT false, -- by the host, before the guest came
  host_answer     varchar(9)  CHECK (host_answer IN ('confirmed','denied')),   -- denied = does not know the guest
  arrived_at      timestamptz,
  ended_at        timestamptz,
  ended_by        bigint      REFERENCES person(id),
  card_returned   boolean,                            -- empty = the guest never had a card
  keep_days       smallint    NOT NULL DEFAULT 30 CHECK (keep_days IN (30,60,90,180,270,365)),   -- until the details are deleted
  CHECK (ends > first_day::timestamp AT TIME ZONE 'Europe/Stockholm'),
  CHECK ((plate_enc IS NULL) = (plate_bidx IS NULL)),
  CHECK ((ended_at IS NULL) = (ended_by IS NULL)),
  CHECK (NOT preregistered OR (host_person_id = registered_by AND host_email_enc IS NOT NULL AND guest_email_enc IS NOT NULL)),
  CHECK (person_id NOT IN (registered_by, ended_by)),
  CHECK (person_id IS DISTINCT FROM host_person_id)
);
CREATE UNIQUE INDEX ux_visit_open ON guest_visit (person_id) WHERE ended_at IS NULL;      -- one visit at a time
CREATE INDEX ix_visit_host  ON guest_visit (host_person_id);
CREATE INDEX ix_visit_plate ON guest_visit (plate_bidx) WHERE ended_at IS NULL;

CREATE TABLE guest_visit_zone (                       -- the access asked for, for the whole site
  visit_id bigint NOT NULL REFERENCES guest_visit(id),
  zone_id  int    NOT NULL REFERENCES zone(id),
  PRIMARY KEY (visit_id, zone_id)
);

-- The end of the visit going on at that time: arrived and not checked out. Empty = none.
CREATE FUNCTION visit_ends(p_person bigint, p_at timestamptz) RETURNS timestamptz LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT ends FROM guest_visit WHERE person_id = p_person AND arrived_at IS NOT NULL AND ended_at IS NULL AND ends > p_at;
$$;

-- As in issued_cards.sql, plus the visit. A guest has no work, so the visit alone decides how long a card lasts.
CREATE OR REPLACE FUNCTION work_ends(p_person bigint, p_at timestamptz) RETURNS timestamptz LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT max(e) FROM (
    SELECT CASE WHEN valid_to IS NULL THEN 'infinity'::timestamptz
                ELSE (valid_to + 1)::timestamp AT TIME ZONE 'Europe/Stockholm' END AS e
      FROM employment WHERE person_id = p_person
       AND valid_from <= (p_at AT TIME ZONE 'Europe/Stockholm')::date
       AND (valid_to IS NULL OR valid_to >= (p_at AT TIME ZONE 'Europe/Stockholm')::date)
    UNION ALL
    SELECT valid_to FROM external_assignment
     WHERE person_id = p_person AND status = 1 AND valid_from <= p_at AND valid_to > p_at
    UNION ALL
    SELECT visit_ends(p_person, p_at)) x;
$$;

-- A guest: has been registered for a visit, and is neither employed nor assigned
CREATE FUNCTION is_guest(p_person bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM guest_visit WHERE person_id = p_person)
     AND NOT EXISTS (SELECT 1 FROM employment WHERE person_id = p_person
                      AND (valid_to IS NULL OR valid_to >= (now() AT TIME ZONE 'Europe/Stockholm')::date))
     AND NOT EXISTS (SELECT 1 FROM external_assignment WHERE person_id = p_person AND status = 1 AND valid_to > now());
$$;

-- What a visit is about never changes; a plate can be corrected, but only on arrival. After the end only keep_days changes.
CREATE FUNCTION protect_visit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE free text[] := ARRAY['keep_days','updated_at','updated_by','row_version'];
BEGIN
  IF (NEW.person_id, NEW.location_id, NEW.host_person_id, NEW.first_day, NEW.registered_by, NEW.preregistered, NEW.code)
     IS DISTINCT FROM (OLD.person_id, OLD.location_id, OLD.host_person_id, OLD.first_day, OLD.registered_by, OLD.preregistered, OLD.code)
     OR NEW.ends > OLD.ends
     OR (OLD.ended_at IS NOT NULL AND to_jsonb(NEW) - free IS DISTINCT FROM to_jsonb(OLD) - free)
     OR (OLD.arrived_at IS NOT NULL AND (NEW.arrived_at IS DISTINCT FROM OLD.arrived_at OR NEW.plate_bidx IS DISTINCT FROM OLD.plate_bidx))
     OR (OLD.host_answer IS NOT NULL AND NEW.host_answer IS DISTINCT FROM OLD.host_answer) THEN
    RAISE EXCEPTION 'A visit cannot be rewritten or extended; end it and register a new one'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_protect BEFORE UPDATE ON guest_visit FOR EACH ROW EXECUTE FUNCTION protect_visit();
CREATE TRIGGER trg_cards   AFTER  UPDATE ON guest_visit FOR EACH ROW EXECUTE FUNCTION shorten_cards();   -- a safety net

--------------------------------------------------------------- The guest's card
ALTER TABLE issued_card
  ADD visit_id bigint REFERENCES guest_visit(id),     -- only on a guest's card
  ALTER photo_id DROP NOT NULL,                       -- the card says GUEST where the photo is; the ID is checked at hand-over
  ADD CONSTRAINT photo_unless_guest CHECK ((photo_id IS NULL) = (visit_id IS NOT NULL));
CREATE UNIQUE INDEX ux_card_visit ON issued_card (visit_id) WHERE visit_id IS NOT NULL AND status <> 'ended';
GRANT SELECT (visit_id) ON issued_card TO app_user;   -- security_reports.sql: a new column needs its own GRANT

-- As in issued_cards.sql, plus the visit
CREATE OR REPLACE FUNCTION protect_card() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE lim timestamptz;
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.kind := (SELECT kind FROM card_design WHERE id = NEW.design_id);     -- always from the design, never typed in
    lim := card_end(NEW.person_id, NEW.design_id, NEW.valid_from);
    IF lim IS NULL THEN RAISE EXCEPTION 'The person has no employment, assignment or visit on that date'; END IF;
    IF NEW.valid_to > lim THEN RAISE EXCEPTION 'The card cannot last beyond %', lim::date; END IF;
    IF NEW.visit_id IS NOT NULL THEN
      IF NEW.kind <> 'id' OR NOT EXISTS (SELECT 1 FROM guest_visit WHERE id = NEW.visit_id AND person_id = NEW.person_id
                                            AND arrived_at IS NOT NULL AND ended_at IS NULL) THEN
        RAISE EXCEPTION 'A guest card needs a visit that is going on'; END IF;
    ELSIF is_guest(NEW.person_id) THEN RAISE EXCEPTION 'A guest only gets a guest card, from order_guest_card()';
    ELSIF NOT EXISTS (SELECT 1 FROM person_photo WHERE id = NEW.photo_id AND person_id = NEW.person_id AND status = 'approved') THEN
      RAISE EXCEPTION 'An approved photo of the same person is required'; END IF;
    RETURN NEW;
  END IF;
  IF (NEW.person_id, NEW.card_no, NEW.credential_id, NEW.photo_id, NEW.visit_id, NEW.design_id, NEW.kind, NEW.printed_enc, NEW.printed_valid_to, NEW.valid_from)
     IS DISTINCT FROM (OLD.person_id, OLD.card_no, OLD.credential_id, OLD.photo_id, OLD.visit_id, OLD.design_id, OLD.kind, OLD.printed_enc, OLD.printed_valid_to, OLD.valid_from)
     OR (OLD.chip_bidx IS NOT NULL AND NEW.chip_bidx IS DISTINCT FROM OLD.chip_bidx) THEN
    RAISE EXCEPTION 'A card cannot be rewritten; issue a new one'; END IF;
  IF NEW.valid_to > OLD.valid_to THEN RAISE EXCEPTION 'A card cannot be extended; issue a new one'; END IF;
  IF NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN
     (('ordered','approved'),('approved','produced'),('produced','active'),
      ('ordered','ended'),('approved','ended'),('produced','ended'),('active','ended')) THEN
    RAISE EXCEPTION 'A card cannot go from % to %', OLD.status, NEW.status; END IF;
  -- The host says they do not know the guest: the card is not printed and not handed over
  IF NEW.status <> OLD.status AND NEW.status IN ('produced','active')
     AND EXISTS (SELECT 1 FROM guest_visit WHERE id = NEW.visit_id AND host_answer = 'denied') THEN
    RAISE EXCEPTION 'The person visited does not know this guest'; END IF;
  RETURN NEW;
END $$;

-- As in card_zones.sql, but a guest's access is given when the card is approved, so the letters are set then
CREATE OR REPLACE FUNCTION fill_card_zones() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE late boolean := false;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    late := NEW.visit_id IS NOT NULL AND OLD.status = 'ordered' AND NEW.status = 'approved';
    IF NEW.site_id IS DISTINCT FROM OLD.site_id OR (NEW.printed_zones IS DISTINCT FROM OLD.printed_zones) THEN
      RAISE EXCEPTION 'A card cannot be rewritten; issue a new one'; END IF;
    IF NOT late THEN RETURN NEW; END IF;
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

-- Access for a guest never starts without a visit and never outlasts it, whoever gives it and however
CREATE FUNCTION limit_guest_access() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE e timestamptz;
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.valid_to <= OLD.valid_to THEN RETURN NEW; END IF;      -- shortened or revoked
  IF NOT is_guest(NEW.person_id) THEN RETURN NEW; END IF;
  e := visit_ends(NEW.person_id, now());
  IF e IS NULL THEN RAISE EXCEPTION 'The guest has no visit going on'; END IF;
  NEW.valid_to := LEAST(NEW.valid_to, e);
  RETURN NEW;
END $$;
CREATE TRIGGER trg_guest BEFORE INSERT OR UPDATE ON access_right        FOR EACH ROW EXECUTE FUNCTION limit_guest_access();
CREATE TRIGGER trg_guest BEFORE INSERT OR UPDATE ON access_group_member FOR EACH ROW EXECUTE FUNCTION limit_guest_access();

---------------------------------------------------------- Registering a visit
-- May I work with guests at this site? Issuers only when the setting is on.
CREATE FUNCTION may_guest(p_action text, p_location bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM active_rights(my_account()) g
      JOIN data_role r     ON r.id = g.role_id
      JOIN location_tree t ON t.ancestor_id = g.location_id AND t.descendant_id = p_location
     WHERE EXISTS (SELECT 1 FROM data_role_permission p
                    WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                      AND p.class_code = 'guest' AND p.action = p_action)
       AND (r.code <> 'issuer' OR p_action = 'read' OR (SELECT issuer_guests FROM guest_policy)));
$$;

CREATE FUNCTION new_ticket_code() RETURNS char(9) LANGUAGE plpgsql VOLATILE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE abc text := '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'; b bytea; c text;     -- 32 characters, none that look alike
BEGIN
  LOOP
    b := sha256(convert_to(gen_random_uuid()::text || gen_random_uuid()::text, 'UTF8'));
    SELECT string_agg(substr(abc, get_byte(b, i) % 32 + 1, 1) || CASE i WHEN 3 THEN '-' ELSE '' END, '' ORDER BY i)
      INTO c FROM generate_series(0, 7) i;
    IF NOT EXISTS (SELECT 1 FROM guest_visit WHERE code = c) THEN RETURN c; END IF;
  END LOOP;
END $$;

-- Shared by the desk and the host. Not for direct use: the callers check who may do it.
-- p_person is a guest who has been here before; otherwise p_name_enc and p_new_id create the person.
-- p_ref is the visit's public_ref: the application needs it first, since it is part of the encryption.
CREATE FUNCTION add_visit(p_ref uuid, p_person bigint, p_new_id bigint, p_name_enc bytea, p_site bigint, p_host bigint,
  p_host_name_enc bytea, p_host_phone_enc bytea, p_host_email_enc bytea, p_guest_phone_enc bytea, p_guest_email_enc bytea,
  p_company_enc bytea, p_plate_enc bytea, p_plate_bidx bytea, p_key_id smallint, p_first date, p_last date, p_zones int[], p_pre boolean)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint; who bigint := p_person; today date := (now() AT TIME ZONE 'Europe/Stockholm')::date; longest int;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM location l JOIN location_type y ON y.id = l.type_id
                  WHERE l.id = p_site AND y.code = 'site' AND l.status = 1) THEN RAISE EXCEPTION 'Unknown site'; END IF;
  SELECT max_days INTO longest FROM guest_policy;
  IF p_first IS NULL OR p_first NOT BETWEEN today AND today + 90 THEN
    RAISE EXCEPTION 'A visit starts today, or at most 90 days from now'; END IF;
  IF p_last IS NULL OR p_last - p_first + 1 NOT BETWEEN 1 AND longest THEN RAISE EXCEPTION 'A visit lasts 1 to % days', longest; END IF;
  IF COALESCE(cardinality(p_zones), 0) = 0 THEN RAISE EXCEPTION 'Choose at least one zone'; END IF;
  IF EXISTS (SELECT 1 FROM zone WHERE id = ANY (p_zones) AND is_parking) <> (p_plate_enc IS NOT NULL) THEN
    RAISE EXCEPTION 'Parking needs a number plate, and a number plate needs parking'; END IF;
  IF EXISTS (SELECT 1 FROM person_block WHERE person_id IN (p_person, p_host) AND lifted_at IS NULL) THEN
    RAISE EXCEPTION 'The guest or the person visited is blocked'; END IF;
  IF p_host IS NOT NULL AND (is_guest(p_host) OR work_ends(p_host, now()) IS NULL) THEN RAISE EXCEPTION 'No such person to visit'; END IF;
  IF who IS NULL THEN
    IF p_name_enc IS NULL THEN RAISE EXCEPTION 'The guest''s name is required'; END IF;
    INSERT INTO person (id, name_enc, key_id) VALUES (p_new_id, p_name_enc, p_key_id) RETURNING id INTO who;
  ELSIF NOT is_guest(who) THEN RAISE EXCEPTION 'No such guest';
  ELSIF EXISTS (SELECT 1 FROM guest_visit WHERE person_id = who AND ended_at IS NULL) THEN
    RAISE EXCEPTION 'The guest is already registered. End the earlier visit first'; END IF;
  INSERT INTO person_location (person_id, location_id) VALUES (who, p_site) ON CONFLICT DO NOTHING;
  INSERT INTO guest_visit (public_ref, person_id, location_id, company_enc, host_person_id, host_name_enc, host_phone_enc, host_email_enc,
    guest_phone_enc, guest_email_enc, plate_enc, plate_bidx, key_id, code, first_day, ends, registered_by, preregistered, host_answer, arrived_at, keep_days)
  VALUES (p_ref, who, p_site, p_company_enc, p_host, p_host_name_enc, p_host_phone_enc, p_host_email_enc,
    p_guest_phone_enc, p_guest_email_enc, p_plate_enc, p_plate_bidx, p_key_id, new_ticket_code(), p_first,
    (p_last + 1)::timestamp AT TIME ZONE 'Europe/Stockholm', me(), p_pre,
    CASE WHEN p_pre THEN 'confirmed' END, CASE WHEN NOT p_pre THEN now() END,
    COALESCE((SELECT keep_days FROM guest_visit WHERE person_id = who AND host_person_id = p_host ORDER BY id DESC LIMIT 1), 30)) RETURNING id INTO i;
  INSERT INTO guest_visit_zone SELECT DISTINCT i, z FROM unnest(p_zones) z;
  RETURN i;
END $$;

-- At the desk: the guest is here now. Then call order_guest_card() in the same transaction.
CREATE FUNCTION register_guest(p_ref uuid, p_person bigint, p_new_id bigint, p_name_enc bytea, p_site bigint, p_host bigint,
  p_host_name_enc bytea, p_host_phone_enc bytea, p_host_email_enc bytea, p_guest_phone_enc bytea, p_guest_email_enc bytea,
  p_company_enc bytea, p_plate_enc bytea, p_plate_bidx bytea, p_key_id smallint, p_last date, p_zones int[])
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_guest('create', p_site) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF EXISTS (SELECT 1 FROM unnest(p_zones) z WHERE NOT may_give_zone(z, p_site, false)) THEN
    RAISE EXCEPTION 'You cannot give a guest access to that zone'; END IF;
  IF p_person IS NOT NULL AND NOT may_person('basic', 'read', p_person) THEN RAISE EXCEPTION 'No such guest'; END IF;
  IF p_host IS NOT NULL AND NOT may_person('basic', 'read', p_host) THEN RAISE EXCEPTION 'No such person to visit'; END IF;
  RETURN add_visit(p_ref, p_person, p_new_id, p_name_enc, p_site, p_host, p_host_name_enc, p_host_phone_enc, p_host_email_enc,
    p_guest_phone_enc, p_guest_email_enc, p_company_enc, p_plate_enc, p_plate_bidx, p_key_id,
    (now() AT TIME ZONE 'Europe/Stockholm')::date, p_last, p_zones, false);
END $$;

-- The host registers their own guest in advance: the default zones, and parking when there is a plate.
-- No card and no access until the desk has met the guest.
CREATE FUNCTION preregister_guest(p_ref uuid, p_person bigint, p_new_id bigint, p_name_enc bytea, p_site bigint,
  p_host_name_enc bytea, p_host_phone_enc bytea, p_host_email_enc bytea, p_guest_phone_enc bytea, p_guest_email_enc bytea,
  p_company_enc bytea, p_plate_enc bytea, p_plate_bidx bytea, p_key_id smallint, p_first date, p_last date)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := me(); d date := (now() AT TIME ZONE 'Europe/Stockholm')::date;
BEGIN
  IF u IS NULL OR NOT (SELECT host_preregister FROM guest_policy)
     OR NOT EXISTS (SELECT 1 FROM employment WHERE person_id = u AND valid_from <= d AND (valid_to IS NULL OR valid_to >= d)) THEN
    RAISE EXCEPTION 'You cannot pre-register guests'; END IF;
  PERFORM pg_advisory_xact_lock(4714, (u % 2147483647)::int);          -- so the limit holds for two requests at once
  IF (SELECT count(*) FROM guest_visit WHERE registered_by = u AND preregistered AND created_at > now() - interval '1 day') >= 20 THEN
    RAISE EXCEPTION 'At most 20 guests a day. Ask the desk to register more'; END IF;
  IF p_person IS NOT NULL AND NOT EXISTS (SELECT 1 FROM guest_visit WHERE person_id = p_person AND host_person_id = u) THEN
    RAISE EXCEPTION 'No such guest'; END IF;
  RETURN add_visit(p_ref, p_person, p_new_id, p_name_enc, p_site, u, p_host_name_enc, p_host_phone_enc, p_host_email_enc,
    p_guest_phone_enc, p_guest_email_enc, p_company_enc, p_plate_enc, p_plate_bidx, p_key_id, p_first, p_last,
    ARRAY(SELECT id FROM zone WHERE guest_default OR (is_parking AND p_plate_enc IS NOT NULL)), true);
END $$;

-- A pre-registered guest is at the desk. A plate replaces the one given, if they came in another car.
CREATE FUNCTION guest_arrived(p_visit bigint, p_plate_enc bytea DEFAULT NULL, p_plate_bidx bytea DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v guest_visit;
BEGIN
  SELECT * INTO v FROM guest_visit WHERE id = p_visit FOR UPDATE;
  IF v.id IS NULL OR NOT may_guest('update', v.location_id) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF v.arrived_at IS NOT NULL OR v.ended_at IS NOT NULL THEN RAISE EXCEPTION 'The guest is not waiting to arrive'; END IF;
  IF EXISTS (SELECT 1 FROM person_block WHERE person_id IN (v.person_id, v.host_person_id) AND lifted_at IS NULL) THEN
    RAISE EXCEPTION 'The guest or the person visited is blocked'; END IF;
  IF now() < v.first_day::timestamp AT TIME ZONE 'Europe/Stockholm' OR now() >= v.ends THEN
    RAISE EXCEPTION 'Today is not one of the days of the visit'; END IF;
  IF EXISTS (SELECT 1 FROM guest_visit_zone z WHERE z.visit_id = v.id AND NOT may_give_zone(z.zone_id, v.location_id, false)) THEN
    RAISE EXCEPTION 'You cannot give a guest access to that zone'; END IF;
  IF p_plate_enc IS NOT NULL AND v.plate_enc IS NULL THEN RAISE EXCEPTION 'The visit was registered without parking'; END IF;
  UPDATE guest_visit SET arrived_at = now(), plate_enc = COALESCE(p_plate_enc, plate_enc),
         plate_bidx = CASE WHEN p_plate_enc IS NULL THEN plate_bidx ELSE p_plate_bidx END WHERE id = v.id;
END $$;

-- The temporary card, for the rest of the visit. When the host pre-registered the guest, the host counts as the one
-- who ordered it, so the person at the desk may approve it: two people are already behind it.
CREATE FUNCTION order_guest_card(p_id bigint, p_credential_id bigint, p_card_no text, p_visit bigint, p_design int,
  p_printed_enc bytea, p_key_id smallint) RETURNS timestamptz LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v guest_visit; u bigint; ty smallint; e timestamptz;
BEGIN
  SELECT * INTO v FROM guest_visit WHERE id = p_visit FOR UPDATE;
  IF v.id IS NULL OR NOT may_guest('update', v.location_id) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  u := need_card_right('card', 'create', v.person_id);
  SELECT credential_type_id INTO ty FROM card_design WHERE id = p_design AND active AND kind = 'id';
  IF ty IS NULL THEN RAISE EXCEPTION 'Unknown or inactive card design'; END IF;
  e := card_end(v.person_id, p_design, now());
  IF e IS NULL THEN RAISE EXCEPTION 'The guest has no visit going on'; END IF;
  INSERT INTO credential (id, public_ref, person_id, type_id, status, valid_to, alg_id, key_id)
  VALUES (p_credential_id, gen_random_uuid(), v.person_id, ty, 0, e, 1, p_key_id);
  INSERT INTO issued_card (id, card_no, person_id, credential_id, design_id, visit_id, printed_enc, key_id,
    valid_from, valid_to, printed_valid_to, ordered_by, site_id)
  VALUES (p_id, p_card_no, v.person_id, p_credential_id, p_design, v.id, p_printed_enc, p_key_id,
    now(), e, ((e - interval '1 second') AT TIME ZONE 'Europe/Stockholm')::date,
    CASE WHEN v.preregistered THEN v.host_person_id ELSE u END, v.location_id);
  RETURN e;
END $$;

-- As in security_reports.sql, plus guests: their own setting, and the access is given in the same step
CREATE OR REPLACE FUNCTION approve_card(p_card bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint; v guest_visit;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  u := need_card_right('card', 'update', c.person_id);       -- never your own card
  IF c.status <> 'ordered' THEN RAISE EXCEPTION 'Only an ordered card can be approved'; END IF;
  IF u = c.ordered_by AND needs_second(CASE WHEN c.visit_id IS NULL THEN 'card_order' ELSE 'guest' END) THEN
    RAISE EXCEPTION 'A second person must approve the card'; END IF;
  IF c.held AND (u = c.held_by OR NOT is_full_admin_for(c.person_id)) THEN
    RAISE EXCEPTION 'The card is held: an admin other than the one who held it must approve it'; END IF;
  IF c.visit_id IS NOT NULL THEN
    SELECT * INTO v FROM guest_visit WHERE id = c.visit_id FOR UPDATE;
    IF v.ended_at IS NOT NULL OR now() >= v.ends THEN RAISE EXCEPTION 'The visit has ended'; END IF;
    IF EXISTS (SELECT 1 FROM guest_visit_zone z WHERE z.visit_id = v.id AND NOT may_give_zone(z.zone_id, v.location_id, false)) THEN
      RAISE EXCEPTION 'You cannot give a guest access to that zone'; END IF;
    INSERT INTO access_right (person_id, zone_id, location_id, valid_from, valid_to, approved_by)
    SELECT v.person_id, z.zone_id, v.location_id, now(), v.ends, current_setting('app.actor_id')::bigint
      FROM guest_visit_zone z WHERE z.visit_id = v.id
       AND NOT EXISTS (SELECT 1 FROM access_right a WHERE a.person_id = v.person_id AND a.zone_id = z.zone_id
                        AND a.location_id = v.location_id AND a.revoked_at IS NULL AND a.valid_to >= v.ends);    -- a replaced card
  END IF;
  UPDATE issued_card SET status = 'approved', approved_by = u, held = false WHERE id = p_card;    -- held_by stays, as a record
END $$;

-- Shared by the desk and the host. Card, access and requests stop at once.
-- Does the guest still have this card? Also when it has stopped, because it expired or because the host does not know the
-- guest (answer_visit): it must be given back.
CREATE FUNCTION with_guest(c issued_card) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT c.status = 'active' OR c.handed_over_at IS NOT NULL AND COALESCE(c.end_reason IN ('expired','cancelled'), false);
$$;

CREATE FUNCTION close_visit(p_visit bigint, p_returned boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v guest_visit; had boolean;
BEGIN
  SELECT * INTO v FROM guest_visit WHERE id = p_visit;
  SELECT EXISTS (SELECT 1 FROM issued_card c WHERE visit_id = v.id AND with_guest(c)) INTO had;
  UPDATE issued_card c SET end_reason = CASE WHEN p_returned THEN 'returned' ELSE 'lost' END
   WHERE visit_id = v.id AND status = 'ended' AND with_guest(c);          -- already stopped
  UPDATE issued_card SET ended_at = now(), status = 'ended',
         end_reason = CASE WHEN status <> 'active' THEN 'cancelled' WHEN p_returned THEN 'returned' ELSE 'lost' END
   WHERE visit_id = v.id AND status <> 'ended';
  UPDATE access_right SET revoked_at = now(), revoke_reason = 'The visit ended' WHERE person_id = v.person_id AND revoked_at IS NULL;
  UPDATE access_group_member SET revoked_at = now(), revoke_reason = 'The visit ended' WHERE person_id = v.person_id AND revoked_at IS NULL;
  UPDATE limited_access_request SET approved = false, decided_at = now(), decided_by = NULLIF(me(), requested_by)
   WHERE person_id = v.person_id AND decided_at IS NULL;
  UPDATE guest_visit SET ended_at = now(), ended_by = me(), card_returned = CASE WHEN had THEN COALESCE(p_returned, false) END WHERE id = v.id;
END $$;

-- Check a guest out, or remove one who never came. A card that is not given back counts as lost.
CREATE FUNCTION check_out_guest(p_visit bigint, p_card_returned boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v guest_visit;
BEGIN
  SELECT * INTO v FROM guest_visit WHERE id = p_visit FOR UPDATE;
  IF v.id IS NULL OR NOT may_guest('update', v.location_id) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF v.ended_at IS NOT NULL THEN RAISE EXCEPTION 'The visit has already ended'; END IF;
  PERFORM close_visit(p_visit, p_card_returned);
END $$;

------------------------------------------------------ For the person visited
-- Acknowledge the card and how long it lasts, or say that they do not know the guest. Once.
CREATE FUNCTION answer_visit(p_visit bigint, p_known boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF p_known IS NULL THEN RAISE EXCEPTION 'Answer yes or no'; END IF;
  UPDATE guest_visit SET host_answer = CASE WHEN p_known THEN 'confirmed' ELSE 'denied' END
   WHERE id = p_visit AND host_person_id = me() AND arrived_at IS NOT NULL AND ended_at IS NULL AND host_answer IS NULL;
  IF NOT FOUND THEN RAISE EXCEPTION 'There is nothing to answer for this visit'; END IF;
  IF NOT p_known THEN              -- a card that was handed over stops at once, also at the doors (queue_card)
    UPDATE issued_card SET status = 'ended', ended_at = now(), end_reason = 'cancelled' WHERE visit_id = p_visit AND status = 'active';
  END IF;
END $$;

CREATE FUNCTION cancel_visit(p_visit bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM 1 FROM guest_visit WHERE id = p_visit AND host_person_id = me() AND arrived_at IS NULL AND ended_at IS NULL FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Only a visit that has not started can be cancelled'; END IF;
  PERFORM close_visit(p_visit, NULL);
END $$;

---------------------------------------------- How long the details are kept
-- The host marks a recurring guest, or goes back to 30 days. It applies to every visit of this guest to this host, and
-- never changes how long a card or access lasts. For a new guest, call it in the same transaction as preregister_guest().
CREATE FUNCTION keep_guest(p_visit bigint, p_days int) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v guest_visit;
BEGIN
  SELECT * INTO v FROM guest_visit WHERE id = p_visit AND host_person_id = me();
  IF v.id IS NULL THEN RAISE EXCEPTION 'No such visit'; END IF;
  IF p_days IS NULL OR p_days NOT IN (30,60,90,180,270,365) THEN RAISE EXCEPTION 'Choose one of 30, 60, 90, 180, 270, 365 days'; END IF;
  IF v.host_answer = 'denied' AND p_days <> 30 THEN RAISE EXCEPTION 'You have said that you do not know this guest'; END IF;
  UPDATE guest_visit SET keep_days = p_days WHERE person_id = v.person_id AND host_person_id = v.host_person_id AND keep_days <> p_days;
END $$;

-- Nightly job: deletes visits whose time is up, with their cards. When a guest has no visit left, their access rows go too
-- and the name is emptied. The person row stays without a name, since the logs point at it. Counted from check-out, or from
-- the last day when the guest never came. A guest who is not checked out, is blocked or has an open report is kept.
CREATE FUNCTION delete_old_guests() RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v record; cr bigint[]; n int := 0;
BEGIN
  FOR v IN SELECT * FROM guest_visit g
            WHERE CASE WHEN ended_at IS NOT NULL THEN ended_at WHEN arrived_at IS NULL THEN ends END + make_interval(days => keep_days) <= now()
              AND NOT EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = g.person_id AND b.lifted_at IS NULL)
              AND NOT EXISTS (SELECT 1 FROM security_report r WHERE r.person_id = g.person_id AND r.status = 'open') FOR UPDATE LOOP
    DELETE FROM security_report WHERE card_id IN (SELECT id FROM issued_card WHERE visit_id = v.id);
    UPDATE card_scan SET card_id = NULL WHERE card_id IN (SELECT id FROM issued_card WHERE visit_id = v.id);
    WITH d AS (DELETE FROM issued_card WHERE visit_id = v.id RETURNING credential_id) SELECT array_agg(credential_id) INTO cr FROM d;
    DELETE FROM credential WHERE id = ANY (cr);
    DELETE FROM guest_visit_mail WHERE visit_id = v.id;
    DELETE FROM guest_visit_zone WHERE visit_id = v.id;
    DELETE FROM guest_visit WHERE id = v.id;
    IF NOT EXISTS (SELECT 1 FROM guest_visit WHERE person_id = v.person_id) AND work_ends(v.person_id, now()) IS NULL
       AND NOT EXISTS (SELECT 1 FROM employment WHERE person_id = v.person_id)
       AND NOT EXISTS (SELECT 1 FROM external_assignment WHERE person_id = v.person_id) THEN
      DELETE FROM access_right           WHERE person_id = v.person_id;
      DELETE FROM access_group_member    WHERE person_id = v.person_id;
      DELETE FROM limited_access_request WHERE person_id = v.person_id;
      DELETE FROM person_directory_link  WHERE person_id = v.person_id;
      DELETE FROM person_location        WHERE person_id = v.person_id;
      UPDATE person SET name_enc = ''::bytea WHERE id = v.person_id;          -- empty = "Deleted guest"
    END IF;
    n := n + 1;
  END LOOP;
  RETURN n;
END $$;

----------------------------------------------------- Status, and other systems
-- expected, missed, waiting (for approval), ready (to print and hand over), on_site, overdue (not checked out), ended
CREATE FUNCTION visit_status(p_visit bigint) RETURNS text LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN v.ended_at IS NOT NULL THEN 'ended'
              WHEN v.arrived_at IS NULL THEN CASE WHEN now() < v.ends THEN 'expected' ELSE 'missed' END
              WHEN now() >= v.ends THEN 'overdue'
              WHEN EXISTS (SELECT 1 FROM issued_card c WHERE c.visit_id = v.id AND with_guest(c))         THEN 'on_site'
              WHEN EXISTS (SELECT 1 FROM issued_card c WHERE c.visit_id = v.id AND c.handed_over_at IS NOT NULL)
               AND NOT EXISTS (SELECT 1 FROM issued_card c WHERE c.visit_id = v.id AND c.status <> 'ended') THEN 'on_site'    -- lost or stolen, no new card yet
              WHEN EXISTS (SELECT 1 FROM issued_card c WHERE c.visit_id = v.id AND c.status = 'ordered') THEN 'waiting'
              ELSE 'ready' END
    FROM guest_visit v WHERE v.id = p_visit;
$$;

CREATE FUNCTION parking_allowed(p_visit bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((SELECT v.plate_bidx IS NOT NULL AND visit_status(v.id) = 'on_site' AND v.host_answer IS DISTINCT FROM 'denied'
     AND NOT EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = v.person_id AND b.lifted_at IS NULL)
     AND EXISTS (SELECT 1 FROM access_right a JOIN zone z ON z.id = a.zone_id AND z.is_parking
                  WHERE a.person_id = v.person_id AND a.revoked_at IS NULL AND now() >= a.valid_from AND now() < a.valid_to)
    FROM guest_visit v WHERE v.id = p_visit), false);
$$;

-- For a barrier: does this car belong to a guest? No names. No row = unknown car.
CREATE FUNCTION find_vehicle(p_plate_bidx bytea, p_site bigint DEFAULT NULL) RETURNS TABLE (site varchar, last_day date,
  may_park boolean, expected_today boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT l.name, (v.ends AT TIME ZONE 'Europe/Stockholm')::date - 1, parking_allowed(v.id),
         visit_status(v.id) = 'expected' AND v.first_day <= (now() AT TIME ZONE 'Europe/Stockholm')::date
         AND NOT EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = v.person_id AND b.lifted_at IS NULL)
    FROM guest_visit v JOIN location l ON l.id = v.location_id
   WHERE v.plate_bidx = p_plate_bidx AND v.ended_at IS NULL AND (p_site IS NULL OR v.location_id = p_site)
   ORDER BY 3 DESC, 4 DESC, v.id DESC LIMIT 1;
$$;

--------------------------------------------------------------------- E-mail
-- One row per server. location_id empty = the default. A site without a row uses the default.
CREATE TABLE smtp_server (
  id           int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  location_id  bigint       REFERENCES location(id),
  host         varchar(253) NOT NULL,
  port         int          NOT NULL CHECK (port BETWEEN 1 AND 65535),
  security     varchar(8)   NOT NULL CHECK (security IN ('starttls','tls')),   -- never plain text
  username     varchar(200),
  password_enc bytea,
  key_id       smallint,
  from_addr    varchar(254) NOT NULL,
  from_name    varchar(80),
  retired_at   timestamptz,                           -- set it to let the site use the default again
  CHECK (password_enc IS NULL OR (key_id IS NOT NULL AND retired_at IS NULL))
);
CREATE UNIQUE INDEX ux_smtp ON smtp_server (COALESCE(location_id, 0)) WHERE retired_at IS NULL;

-- A new server is never sent the old one's password: give it again in the same UPDATE
CREATE FUNCTION protect_smtp() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.location_id IS DISTINCT FROM OLD.location_id THEN RAISE EXCEPTION 'Add a new row for another site'; END IF;
  IF NEW.retired_at IS NOT NULL OR (NEW.host <> OLD.host AND NEW.password_enc IS NOT DISTINCT FROM OLD.password_enc) THEN
    NEW.password_enc := NULL; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_protect BEFORE UPDATE ON smtp_server FOR EACH ROW EXECUTE FUNCTION protect_smtp();

-- The server that applies at a site: its own, else the default. No row = e-mail is not set up.
CREATE FUNCTION smtp_for(p_site bigint) RETURNS TABLE (own boolean, host varchar, port int, security varchar, username varchar,
  password_enc bytea, key_id smallint, from_addr varchar, from_name varchar)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT s.location_id IS NOT NULL, s.host, s.port, s.security, s.username, s.password_enc, s.key_id, s.from_addr, s.from_name
    FROM smtp_server s WHERE s.retired_at IS NULL AND (s.location_id IS NULL OR s.location_id = p_site)
   ORDER BY s.location_id IS NULL LIMIT 1;
$$;

-- Sent e-mail. Nothing here says who it was for: no name, address, text, visit or person.
CREATE TABLE mail_log (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at          timestamptz NOT NULL DEFAULT now(),
  kind        varchar(9)  NOT NULL CHECK (kind IN ('ticket','notice','cancelled','test')),
  location_id bigint      REFERENCES location(id),
  own_server  boolean     NOT NULL,                   -- the site's own server, or the default
  status      varchar(10) NOT NULL CHECK (status IN ('sent','failed','no_address','not_set_up')),
  error       varchar(60)                             -- one of SISAL's own texts, never the server's answer
              CHECK (error IS NULL OR error !~ '[@0-9]'),
  CHECK (error IS NULL OR status = 'failed')
);
CREATE INDEX ix_mail_log ON mail_log (at);

CREATE TABLE guest_visit_mail (                       -- shown on the visit: did the ticket and the notice go out?
  visit_id bigint      NOT NULL REFERENCES guest_visit(id),
  kind     varchar(9)  NOT NULL CHECK (kind IN ('ticket','notice','cancelled')),
  status   varchar(10) NOT NULL CHECK (status IN ('sent','failed','no_address','not_set_up')),
  PRIMARY KEY (visit_id, kind)
);

-- After every attempt. p_visit is empty for a test mail. A caller sees only its own visits, so p_visit is checked.
CREATE FUNCTION log_mail(p_kind text, p_status text, p_error text, p_site bigint, p_visit bigint DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s bigint := p_site;
BEGIN
  IF p_visit IS NOT NULL THEN
    SELECT location_id INTO s FROM guest_visit WHERE id = p_visit AND (host_person_id = me() OR may_guest('read', location_id));
    IF NOT FOUND THEN RAISE EXCEPTION 'Not allowed'; END IF;
    INSERT INTO guest_visit_mail VALUES (p_visit, p_kind, p_status) ON CONFLICT (visit_id, kind) DO UPDATE SET status = EXCLUDED.status;
  ELSIF p_kind <> 'test' OR NOT may_everywhere('admin', 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  INSERT INTO mail_log (kind, location_id, own_server, status, error)
  VALUES (p_kind, s, COALESCE((SELECT own FROM smtp_for(s)), false), p_status, p_error);
END $$;

-------------------------------- UUID, date, actor and history, as everywhere
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['guest_policy','guest_visit','smtp_server'] LOOP
    EXECUTE format('ALTER TABLE %I
      ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
      ADD created_at timestamptz NOT NULL,
      ADD created_by bigint NOT NULL REFERENCES actor(id),
      ADD updated_at timestamptz,
      ADD updated_by bigint REFERENCES actor(id),
      ADD row_version int NOT NULL', t);
    EXECUTE format('CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION stamp_row()', t);
    EXECUTE format('CREATE TRIGGER trg_history AFTER INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION log_change()', t);
  END LOOP;
END $$;
INSERT INTO guest_policy DEFAULT VALUES;
INSERT INTO approval_policy (code, second_approver, description) VALUES
  ('guest', true, 'Another person approves a guest''s card and access, unless the host registered the guest in advance');
INSERT INTO data_role_permission (role_id, class_code, action)
  SELECT r.id, 'guest', a FROM data_role r, unnest(ARRAY['read','create','update']) a WHERE r.code = 'issuer';

-- For the API: everyone who is here or expected. p_site empty = every site.
CREATE FUNCTION guests_now(p_site bigint DEFAULT NULL) RETURNS TABLE (visit_ref uuid, person_ref uuid, name_enc bytea, company_enc bytea,
  site varchar, host_name_enc bytea, host_phone_enc bytea, plate_enc bytea, status text, first_day date, last_day date, may_park boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT v.public_ref, p.public_ref, p.name_enc, v.company_enc, l.name, v.host_name_enc, v.host_phone_enc, v.plate_enc, visit_status(v.id),
         v.first_day, (v.ends AT TIME ZONE 'Europe/Stockholm')::date - 1, parking_allowed(v.id)
    FROM guest_visit v JOIN person p ON p.id = v.person_id JOIN location l ON l.id = v.location_id
   WHERE v.ended_at IS NULL AND (p_site IS NULL OR v.location_id = p_site);
$$;

------------------------------------------------------------------ Row rules
ALTER TABLE guest_visit      ENABLE ROW LEVEL SECURITY;
ALTER TABLE guest_visit_zone ENABLE ROW LEVEL SECURITY;
ALTER TABLE guest_visit_mail ENABLE ROW LEVEL SECURITY;
ALTER TABLE smtp_server      ENABLE ROW LEVEL SECURITY;
ALTER TABLE guest_policy     ENABLE ROW LEVEL SECURITY;
ALTER TABLE mail_log         ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON guest_visit      FOR SELECT TO app_user USING (host_person_id = me() OR may_guest('read', location_id));
CREATE POLICY p_read ON guest_visit_zone FOR SELECT TO app_user USING (EXISTS (SELECT 1 FROM guest_visit v WHERE v.id = visit_id));
CREATE POLICY p_read ON guest_visit_mail FOR SELECT TO app_user USING (EXISTS (SELECT 1 FROM guest_visit v WHERE v.id = visit_id));
CREATE POLICY p_read ON guest_policy     FOR SELECT TO app_user USING (true);
CREATE POLICY p_edit ON guest_policy     FOR UPDATE TO app_admin USING (may_everywhere('admin', 'update'));
CREATE POLICY p_all  ON smtp_server      FOR ALL    TO app_admin USING (may_everywhere('admin', 'update'));
CREATE POLICY p_read ON mail_log         FOR SELECT TO app_admin USING (may_everywhere('admin', 'read'));

REVOKE ALL ON guest_policy, guest_visit, guest_visit_zone, guest_visit_mail, smtp_server, mail_log FROM PUBLIC;
GRANT SELECT ON guest_policy, guest_visit, guest_visit_zone, guest_visit_mail TO app_user;      -- written only by the functions
GRANT UPDATE (issuer_guests, host_preregister, max_days) ON guest_policy TO app_admin;
GRANT SELECT (id, public_ref, location_id, host, port, security, username, from_addr, from_name, retired_at) ON smtp_server TO app_admin;
GRANT INSERT (location_id, host, port, security, username, password_enc, key_id, from_addr, from_name),
      UPDATE (host, port, security, username, password_enc, key_id, from_addr, from_name, retired_at) ON smtp_server TO app_admin;
GRANT SELECT ON mail_log TO app_admin;

REVOKE ALL ON FUNCTION visit_ends(bigint,timestamptz), is_guest(bigint), new_ticket_code(), may_guest(text,bigint),
  add_visit(uuid,bigint,bigint,bytea,bigint,bigint,bytea,bytea,bytea,bytea,bytea,bytea,bytea,bytea,smallint,date,date,int[],boolean),
  register_guest(uuid,bigint,bigint,bytea,bigint,bigint,bytea,bytea,bytea,bytea,bytea,bytea,bytea,bytea,smallint,date,int[]),
  preregister_guest(uuid,bigint,bigint,bytea,bigint,bytea,bytea,bytea,bytea,bytea,bytea,bytea,bytea,smallint,date,date),
  guest_arrived(bigint,bytea,bytea), order_guest_card(bigint,bigint,text,bigint,int,bytea,smallint), with_guest(issued_card), close_visit(bigint,boolean),
  check_out_guest(bigint,boolean), answer_visit(bigint,boolean), cancel_visit(bigint), keep_guest(bigint,int), delete_old_guests(), visit_status(bigint), parking_allowed(bigint),
  guests_now(bigint), find_vehicle(bytea,bigint), smtp_for(bigint), log_mail(text,text,text,bigint,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION may_guest(text,bigint), visit_status(bigint), parking_allowed(bigint), smtp_for(bigint),
  preregister_guest(uuid,bigint,bigint,bytea,bigint,bytea,bytea,bytea,bytea,bytea,bytea,bytea,bytea,smallint,date,date),
  answer_visit(bigint,boolean), cancel_visit(bigint), keep_guest(bigint,int), log_mail(text,text,text,bigint,bigint) TO app_user;
GRANT EXECUTE ON FUNCTION
  register_guest(uuid,bigint,bigint,bytea,bigint,bigint,bytea,bytea,bytea,bytea,bytea,bytea,bytea,bytea,smallint,date,int[]),
  guest_arrived(bigint,bytea,bytea), order_guest_card(bigint,bigint,text,bigint,int,bytea,smallint), check_out_guest(bigint,boolean) TO app_admin;
GRANT EXECUTE ON FUNCTION delete_old_guests() TO app_sync;
GRANT EXECUTE ON FUNCTION guests_now(bigint), find_vehicle(bytea,bigint) TO app_api;
COMMIT;
