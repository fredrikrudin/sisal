-- Documentation: sites.md
-- CENTRAL database: several sites in one installation: settings, zones, blocks, logs, e-mail and admins per site (PostgreSQL 15+)
-- Run after consent_reply.sql, as the owner of the tables.
--
-- Rights were already given per place (admin_right.location_id), so admins, cards, access and guests follow the site before
-- this script. It adds what was the same for everyone: a site may now differ, and its own admins may look after it.
-- The same rules for the demo are in web/sisal_web/sites.py.
BEGIN;

-- The site a place belongs to. Empty for the organisation and for an unknown place.
CREATE FUNCTION site_of(p_location bigint) RETURNS bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT l.id FROM location_tree t JOIN location l ON l.id = t.ancestor_id JOIN location_type y ON y.id = l.type_id
   WHERE t.descendant_id = p_location AND y.code = 'site' ORDER BY t.depth LIMIT 1;
$$;

------------------------------------------------------------ Settings per site
-- Up to two rows per site. 'org' is set by an admin of every site and may be any value; 'site' is set by the site's own
-- admins and only makes a rule stricter. An empty column = the default (approval_policy, guest_policy, data_role_zone).
CREATE TABLE site_policy (
  location_id      bigint     NOT NULL REFERENCES location(id),
  set_by           varchar(4) NOT NULL CHECK (set_by IN ('org','site')),
  card_order       boolean,                            -- a second person approves cards
  limited_access   boolean,                            -- ... and access given by an issuer
  guest            boolean,                            -- ... and guests
  issuer_guests    boolean,
  host_preregister boolean,
  guest_scan       boolean,
  max_days         smallint   CHECK (max_days BETWEEN 1 AND 365),
  issuer_zones     int[],                              -- the shared zones an issuer may give here
  PRIMARY KEY (location_id, set_by)
);

-- What applies at a site: the stricter of the site's own choice and what it starts from. With p_own false: only what it
-- starts from. Empty p_site = the default. Empty issuer_zones = the zones of the role.
CREATE FUNCTION site_rules(p_site bigint, p_own boolean DEFAULT true) RETURNS site_policy LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE g guest_policy; o site_policy; s site_policy; r site_policy;
BEGIN
  SELECT * INTO g FROM guest_policy;
  SELECT * INTO o FROM site_policy WHERE location_id = p_site AND set_by = 'org';
  SELECT * INTO s FROM site_policy WHERE location_id = p_site AND set_by = 'site' AND p_own;
  r.location_id      := p_site;
  r.card_order       := COALESCE(o.card_order,       needs_second('card_order'))     OR COALESCE(s.card_order, false);
  r.limited_access   := COALESCE(o.limited_access,   needs_second('limited_access')) OR COALESCE(s.limited_access, false);
  r.guest            := COALESCE(o.guest,            needs_second('guest'))          OR COALESCE(s.guest, false);
  r.issuer_guests    := COALESCE(o.issuer_guests,    g.issuer_guests)    AND COALESCE(s.issuer_guests, true);
  r.host_preregister := COALESCE(o.host_preregister, g.host_preregister) AND COALESCE(s.host_preregister, true);
  r.guest_scan       := COALESCE(o.guest_scan,       g.guest_scan)       AND COALESCE(s.guest_scan, true);
  r.max_days         := LEAST(COALESCE(o.max_days, g.max_days), s.max_days);
  r.issuer_zones     := CASE WHEN s.issuer_zones IS NULL THEN o.issuer_zones WHEN o.issuer_zones IS NULL THEN s.issuer_zones
                             ELSE ARRAY(SELECT unnest(o.issuer_zones) INTERSECT SELECT unnest(s.issuer_zones)) END;
  RETURN r;
END $$;

CREATE FUNCTION needs_second(p_code text, p_site bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((to_jsonb(site_rules(p_site)) ->> p_code)::boolean, true)             -- unknown = safe
   WHERE p_code IN ('card_order', 'limited_access', 'guest') UNION ALL
  SELECT needs_second(p_code) WHERE p_code NOT IN ('card_order', 'limited_access', 'guest');
$$;

-- Turning off a second approver takes two admins, whether for everyone or at one site. Turning it on takes one.
CREATE TABLE second_off_request (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code        varchar(30) NOT NULL CHECK (code IN ('card_order','limited_access','guest')),
  location_id bigint      REFERENCES location(id),     -- the site. Empty = the default
  set_by      varchar(4)  NOT NULL CHECK (set_by IN ('org','site')),     -- as in site_policy
  value       boolean     CHECK (NOT value),           -- what is saved: false, or empty = back to a default that is off
  asked_by    bigint      NOT NULL REFERENCES admin_account(id),
  asked_at    timestamptz NOT NULL DEFAULT now(),
  valid_to    timestamptz NOT NULL DEFAULT now() + interval '7 days',
  answered_by bigint      REFERENCES person(id),
  answered_at timestamptz,
  confirmed   boolean,
  CHECK (location_id IS NOT NULL OR set_by = 'org')
);
-- The latest question counts
CREATE UNIQUE INDEX ux_second_off_open ON second_off_request (code, COALESCE(location_id, 0)) WHERE answered_at IS NULL;

-- For the functions below only
CREATE FUNCTION ask_second_off(p_code text, p_site bigint, p_set_by text, p_value boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  UPDATE second_off_request SET answered_by = me(), answered_at = now(), confirmed = false
   WHERE code = p_code AND location_id IS NOT DISTINCT FROM p_site AND answered_at IS NULL;
  INSERT INTO second_off_request (code, location_id, set_by, value, asked_by) VALUES (p_code, p_site, p_set_by, p_value, my_account());
END $$;

-- Save checked values. What an admin of every site decides also replaces the site's own choice
CREATE FUNCTION save_site_policy(p_site bigint, p_values jsonb, p_set_by text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r site_policy; n site_policy;
BEGIN
  INSERT INTO site_policy (location_id, set_by) VALUES (p_site, p_set_by) ON CONFLICT DO NOTHING;
  FOR r IN SELECT * FROM site_policy WHERE location_id = p_site AND (p_set_by = 'org' OR set_by = 'site') FOR UPDATE LOOP
    n := jsonb_populate_record(r, CASE WHEN r.set_by <> p_set_by
           THEN (SELECT COALESCE(jsonb_object_agg(x, NULL), '{}') FROM jsonb_object_keys(p_values) x) ELSE p_values END);
    UPDATE site_policy SET card_order = n.card_order, limited_access = n.limited_access, guest = n.guest, issuer_guests = n.issuer_guests,
           host_preregister = n.host_preregister, guest_scan = n.guest_scan, max_days = n.max_days, issuer_zones = n.issuer_zones
     WHERE location_id = p_site AND set_by = r.set_by;
  END LOOP;
END $$;

-- As in issuer_role.sql, but turning it off only asks another admin
CREATE OR REPLACE FUNCTION set_approval_policy(p_code text, p_on boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE before boolean;
BEGIN
  IF NOT may_everywhere('admin', 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF p_on IS NULL THEN RAISE EXCEPTION 'Answer yes or no'; END IF;
  SELECT second_approver INTO before FROM approval_policy WHERE code = p_code FOR UPDATE;
  IF before IS NULL THEN RAISE EXCEPTION 'Unknown setting'; END IF;
  IF before AND NOT p_on THEN PERFORM ask_second_off(p_code, NULL, 'org', false);
  ELSE UPDATE approval_policy SET second_approver = p_on WHERE code = p_code; END IF;
END $$;

-- Another admin, who could have asked the same, confirms. Or anyone who could, the asker too, drops the question.
CREATE FUNCTION answer_second_off(p_id bigint, p_ok boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE q second_off_request; asker admin_account;
BEGIN
  IF p_ok IS NULL THEN RAISE EXCEPTION 'Answer yes or no'; END IF;
  SELECT * INTO q FROM second_off_request WHERE id = p_id FOR UPDATE;
  IF q.id IS NULL OR q.answered_at IS NOT NULL OR q.valid_to <= now()
     OR NOT (CASE WHEN q.set_by = 'org' THEN may_everywhere('admin', 'update') ELSE may_at('admin', 'update', q.location_id) END) THEN
    RAISE EXCEPTION 'No such question'; END IF;
  IF p_ok THEN
    SELECT * INTO asker FROM admin_account WHERE id = q.asked_by;
    IF asker.owner_id = me() THEN RAISE EXCEPTION 'Another admin must confirm that the second approver is turned off'; END IF;
    IF asker.status <> 'active' OR asker.valid_to <= now() OR blocked_at(asker.owner_id, q.location_id) THEN
      RAISE EXCEPTION 'The one who asked is no longer an admin'; END IF;
  END IF;
  UPDATE second_off_request SET answered_by = me(), answered_at = now(), confirmed = p_ok WHERE id = p_id;
  IF NOT p_ok THEN RETURN; END IF;
  IF q.location_id IS NULL THEN UPDATE approval_policy SET second_approver = false WHERE code = q.code;
  ELSE PERFORM save_site_policy(q.location_id, jsonb_build_object(q.code, q.value), q.set_by); END IF;
END $$;

-- p_values holds only what changes, e.g. '{"max_days": 14, "guest": null}'. null goes back to the default. An admin of
-- every site may choose any value. An admin of the site only one that is as strict as what the site starts from, or stricter.
-- A value that would turn off a second approver waits in second_off_request; the others are saved at once.
CREATE FUNCTION set_site_policy(p_site bigint, p_values jsonb) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE org boolean := may_everywhere('admin', 'update'); f site_policy; n site_policy; k text; v boolean;
BEGIN
  IF p_site IS NULL OR site_of(p_site) IS DISTINCT FROM p_site THEN RAISE EXCEPTION 'No such site'; END IF;
  IF NOT may_at('admin', 'update', p_site) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  FOR k IN SELECT jsonb_object_keys(p_values) LOOP
    IF k NOT IN ('card_order','limited_access','guest','issuer_guests','host_preregister','guest_scan','max_days','issuer_zones') THEN
      RAISE EXCEPTION '% is the same for every site', k; END IF;
  END LOOP;
  n := jsonb_populate_record(NULL::site_policy, p_values);
  IF EXISTS (SELECT 1 FROM unnest(n.issuer_zones) x WHERE x IS NULL OR NOT EXISTS
               (SELECT 1 FROM zone z WHERE z.id = x AND z.location_id IS NULL AND z.min_factors = 1 AND NOT z.explicit_only)) THEN
    RAISE EXCEPTION 'Issuers cannot be allowed to give that zone'; END IF;
  f := site_rules(p_site, false);
  IF NOT org AND ((f.card_order AND NOT n.card_order) OR (f.limited_access AND NOT n.limited_access) OR (f.guest AND NOT n.guest)
      OR (n.issuer_guests AND NOT f.issuer_guests) OR (n.host_preregister AND NOT f.host_preregister) OR (n.guest_scan AND NOT f.guest_scan)
      OR n.max_days > f.max_days OR NOT n.issuer_zones <@ f.issuer_zones) THEN
    RAISE EXCEPTION 'A site can only be stricter than the default. An admin of every site can allow more'; END IF;
  FOR k IN SELECT x FROM jsonb_object_keys(p_values) x WHERE x IN ('card_order','limited_access','guest') LOOP
    v := (p_values ->> k)::boolean;
    IF needs_second(k, p_site) AND NOT (CASE WHEN org THEN COALESCE(v, needs_second(k))
                                             ELSE COALESCE(v, false) OR (to_jsonb(f) ->> k)::boolean END) THEN
      PERFORM ask_second_off(k, p_site, CASE WHEN org THEN 'org' ELSE 'site' END, v);
      p_values := p_values - k;
    END IF;
  END LOOP;
  PERFORM save_site_policy(p_site, p_values, CASE WHEN org THEN 'org' ELSE 'site' END);
END $$;

----------------------------------------------------- Zones of one site, and places
-- Empty location_id = shared by every site. A letter on the card still means the same everywhere.
ALTER TABLE zone
  ADD location_id bigint  REFERENCES location(id),
  ADD issuers     boolean NOT NULL DEFAULT false,      -- a zone-limited role may give this own zone
  ADD CONSTRAINT issuers_own_zone CHECK (NOT issuers OR (location_id IS NOT NULL AND min_factors = 1 AND NOT explicit_only));

CREATE FUNCTION zone_used_at(p_zone int, p_location bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM zone WHERE id = p_zone AND (location_id IS NULL OR location_id = site_of(p_location)));
$$;

CREATE FUNCTION check_zone_site() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE at bigint;
BEGIN
  IF TG_TABLE_NAME = 'zone' THEN
    IF TG_OP = 'UPDATE' AND NEW.location_id IS DISTINCT FROM OLD.location_id THEN RAISE EXCEPTION 'A zone cannot be moved to another site'; END IF;
    IF NEW.location_id IS NOT NULL AND site_of(NEW.location_id) IS DISTINCT FROM NEW.location_id THEN RAISE EXCEPTION 'No such site'; END IF;
    RETURN NEW;
  END IF;
  IF NEW.zone_id IS NULL THEN RETURN NEW; END IF;
  at := CASE TG_TABLE_NAME WHEN 'location'         THEN COALESCE(site_of((to_jsonb(NEW) ->> 'id')::bigint), site_of((to_jsonb(NEW) ->> 'parent_id')::bigint))
                           WHEN 'guest_visit_zone' THEN (SELECT location_id FROM guest_visit WHERE id = (to_jsonb(NEW) ->> 'visit_id')::bigint)
                           ELSE (to_jsonb(NEW) ->> 'location_id')::bigint END;
  IF NOT zone_used_at(NEW.zone_id, at) THEN RAISE EXCEPTION 'That zone is not used at this site'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_zone_site BEFORE INSERT OR UPDATE ON zone             FOR EACH ROW EXECUTE FUNCTION check_zone_site();
CREATE TRIGGER trg_zone_site BEFORE INSERT OR UPDATE ON location         FOR EACH ROW EXECUTE FUNCTION check_zone_site();
CREATE TRIGGER trg_zone_site BEFORE INSERT           ON access_right     FOR EACH ROW EXECUTE FUNCTION check_zone_site();
CREATE TRIGGER trg_zone_site BEFORE INSERT           ON guest_visit_zone FOR EACH ROW EXECUTE FUNCTION check_zone_site();

-- Empty p_site = a shared zone, only for admins of every site
CREATE FUNCTION add_zone(p_id int, p_name text, p_site bigint, p_card_zone smallint, p_min_factors smallint DEFAULT 1, p_issuers boolean DEFAULT false)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT (CASE WHEN p_site IS NULL THEN may_everywhere('zones', 'create') ELSE may_at('zones', 'create', p_site) END) THEN
    RAISE EXCEPTION 'Not allowed'; END IF;
  INSERT INTO zone (id, name, location_id, card_zone_id, min_factors, issuers)
  VALUES (p_id, p_name, p_site, p_card_zone, p_min_factors, p_issuers);
END $$;

-- A new site needs every site; a place below a site only that site. Places are never moved (location_tree).
CREATE FUNCTION add_place(p_id bigint, p_parent bigint, p_type text, p_code text, p_name text, p_environment text, p_zone int DEFAULT NULL)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF p_parent IS NULL THEN RAISE EXCEPTION 'No such place'; END IF;
  IF p_type = 'site' THEN
    IF NOT may_everywhere('zones', 'create') THEN RAISE EXCEPTION 'Only an admin of every site can add a site'; END IF;
    IF site_of(p_parent) IS NOT NULL THEN RAISE EXCEPTION 'A site cannot be inside another site'; END IF;
  ELSIF site_of(p_parent) IS NULL OR NOT may_at('zones', 'create', p_parent) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  INSERT INTO location (id, parent_id, type_id, code, name, environment, zone_id)
  VALUES (p_id, p_parent, (SELECT id FROM location_type WHERE code = p_type), p_code, p_name, p_environment, p_zone);
END $$;

-- As in issuer_role.sql, plus: the zone must be used at the place, a zone-limited role gives what the site's settings say,
-- and the site's own zones that are marked for it
CREATE FUNCTION limited_zone(p_role smallint, p_zone int, p_site bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM zone z, site_rules(p_site) s, site_rules(p_site, false) f
     WHERE z.id = p_zone AND CASE WHEN z.location_id IS NOT NULL THEN z.location_id = p_site AND z.issuers
       ELSE (f.issuer_zones IS NOT NULL OR EXISTS (SELECT 1 FROM data_role_zone d WHERE d.role_id = p_role AND d.zone_id = p_zone))
        AND (s.issuer_zones IS NULL OR p_zone = ANY (s.issuer_zones)) END);
$$;
CREATE OR REPLACE FUNCTION may_give_zone(p_zone int, p_location bigint, p_direct boolean) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT zone_used_at(p_zone, p_location) AND EXISTS (
    SELECT 1 FROM active_rights(my_account()) g
      JOIN location_tree t ON t.ancestor_id = g.location_id AND t.descendant_id = p_location
     WHERE EXISTS (SELECT 1 FROM data_role_permission p
                    WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                      AND p.class_code = 'access' AND p.action = 'create')
       AND (NOT EXISTS (SELECT 1 FROM data_role_zone z WHERE z.role_id = g.role_id)
            OR (limited_zone(g.role_id, p_zone, site_of(p_location))
                AND (NOT p_direct OR NOT needs_second('limited_access', site_of(p_location))))));
$$;

------------------------------------------------------------ Blocks at one site
-- person_block still stops a person everywhere. A site can shut anyone out of itself, also people from another site.
CREATE TABLE person_site_block (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person_id   bigint       NOT NULL REFERENCES person(id),
  location_id bigint       NOT NULL REFERENCES location(id),   -- the site
  reason      varchar(200) NOT NULL CHECK (length(trim(reason)) >= 5),
  blocked_at  timestamptz  NOT NULL DEFAULT now(),
  lifted_at   timestamptz
);
CREATE UNIQUE INDEX ux_site_block_active ON person_site_block (person_id, location_id) WHERE lifted_at IS NULL;
CREATE TRIGGER trg_queue AFTER INSERT ON person_site_block FOR EACH ROW EXECUTE FUNCTION queue_block();
ALTER TABLE person_block ADD by_org boolean NOT NULL DEFAULT false;     -- by an admin of every site, who must also lift it

CREATE FUNCTION blocked_at(p_person bigint, p_location bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM person_block WHERE person_id = p_person AND lifted_at IS NULL)
      OR EXISTS (SELECT 1 FROM person_site_block WHERE person_id = p_person AND location_id = site_of(p_location) AND lifted_at IS NULL);
$$;

-- Does the account work somewhere that I do not? Then it is not mine to change, pause or stop.
CREATE FUNCTION outranks_me(p_account bigint, p_class text, p_action text) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM admin_right g WHERE g.account_id = p_account AND g.revoked_at IS NULL AND now() < g.valid_to
                  AND NOT may_at(p_class, p_action, g.location_id));
$$;

-- Empty p_site = everywhere: only for my own people, and never someone whose admin account reaches further than mine.
-- An issuer has no 'access' 'update', so an issuer blocks nobody. The sync to the sites starts by itself.
CREATE FUNCTION set_block(p_person bigint, p_site bigint, p_blocked boolean, p_reason text DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE org boolean := may_everywhere('access', 'update');
BEGIN
  IF me() IS NULL OR p_person = me() THEN RAISE EXCEPTION 'You cannot block or unblock yourself'; END IF;
  IF p_blocked IS NULL THEN RAISE EXCEPTION 'Answer yes or no'; END IF;
  IF p_blocked AND length(trim(COALESCE(p_reason, ''))) < 5 THEN RAISE EXCEPTION 'State why the person is blocked'; END IF;
  IF NOT may_person('basic', 'read', p_person) THEN RAISE EXCEPTION 'No such person'; END IF;
  IF p_site IS NOT NULL THEN
    IF site_of(p_site) IS DISTINCT FROM p_site OR NOT may_at('access', 'update', p_site) THEN RAISE EXCEPTION 'Not allowed'; END IF;
    IF p_blocked THEN
      INSERT INTO person_site_block (person_id, location_id, reason) VALUES (p_person, p_site, p_reason)
      ON CONFLICT (person_id, location_id) WHERE lifted_at IS NULL DO NOTHING;
    ELSE UPDATE person_site_block SET lifted_at = now() WHERE person_id = p_person AND location_id = p_site AND lifted_at IS NULL; END IF;
    RETURN;
  END IF;
  IF NOT may_person('access', 'update', p_person) THEN RAISE EXCEPTION 'Only an admin of the person''s home site can do that'; END IF;
  IF EXISTS (SELECT 1 FROM admin_account a WHERE a.owner_id = p_person AND a.status <> 'closed' AND outranks_me(a.id, 'access', 'update')) THEN
    RAISE EXCEPTION 'The person is an admin at more sites than you are'; END IF;
  IF NOT org AND EXISTS (SELECT 1 FROM person_block WHERE person_id = p_person AND lifted_at IS NULL AND by_org) THEN
    RAISE EXCEPTION 'An admin of every site set this block, and must lift it'; END IF;
  IF p_blocked THEN
    INSERT INTO person_block (person_id, reason, by_org) VALUES (p_person, p_reason, org)
    ON CONFLICT (person_id) WHERE lifted_at IS NULL DO UPDATE SET by_org = person_block.by_org OR EXCLUDED.by_org;
  ELSE UPDATE person_block SET lifted_at = now() WHERE person_id = p_person AND lifted_at IS NULL; END IF;
END $$;

-- As in access_groups_and_site_sync.sql, plus the block at one site: doors, the sync and the letters on a card all read this
CREATE OR REPLACE VIEW door_right WITH (security_invoker = true) AS
WITH src AS (
  SELECT ar.public_ref AS source_ref, ar.person_id, ap.id AS access_point_id, ar.valid_from, ar.valid_to
    FROM access_right ar
    JOIN location_tree t  ON t.ancestor_id = ar.location_id
    JOIN location_zone lz ON lz.location_id = t.descendant_id AND lz.zone_id = ar.zone_id
    JOIN access_point ap  ON ap.to_location_id = t.descendant_id
   WHERE ar.revoked_at IS NULL
  UNION ALL
  SELECT m.public_ref, m.person_id, d.access_point_id, m.valid_from, m.valid_to
    FROM access_group_member m
    JOIN access_group_door d ON d.group_id = m.group_id
   WHERE m.revoked_at IS NULL)
SELECT s.*, z.min_factors, z.max_offline
  FROM src s
  JOIN access_point ap  ON ap.id = s.access_point_id AND ap.status = 1
  JOIN location_zone lz ON lz.location_id = ap.to_location_id
  JOIN zone z           ON z.id = lz.zone_id
 WHERE NOT EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = s.person_id AND b.lifted_at IS NULL)
   AND NOT EXISTS (SELECT 1 FROM person_site_block b JOIN location_tree x ON x.ancestor_id = b.location_id
                    WHERE b.person_id = s.person_id AND b.lifted_at IS NULL AND x.descendant_id = ap.to_location_id)
   AND NOT EXISTS (SELECT 1 FROM location_tree x JOIN location l ON l.id = x.ancestor_id
                    WHERE x.descendant_id = ap.to_location_id AND l.status <> 1);

-------------------------------------------------------------- Guests and cards
CREATE OR REPLACE FUNCTION may_guest(p_action text, p_location bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM active_rights(my_account()) g
      JOIN data_role r     ON r.id = g.role_id
      JOIN location_tree t ON t.ancestor_id = g.location_id AND t.descendant_id = p_location
     WHERE EXISTS (SELECT 1 FROM data_role_permission p
                    WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                      AND p.class_code = 'guest' AND p.action = p_action)
       AND (r.code <> 'issuer' OR p_action = 'read' OR (site_rules(site_of(p_location))).issuer_guests));
$$;
CREATE FUNCTION check_visit_block() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF blocked_at(NEW.person_id, NEW.location_id) OR blocked_at(NEW.host_person_id, NEW.location_id) THEN
    RAISE EXCEPTION 'The guest or the person visited is blocked'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_block  BEFORE INSERT ON guest_visit FOR EACH ROW EXECUTE FUNCTION check_visit_block();
CREATE TRIGGER trg_block2 BEFORE UPDATE OF arrived_at ON guest_visit FOR EACH ROW EXECUTE FUNCTION check_visit_block();

-- Somebody who is blocked gets no new card, and no access where the block counts: it would start to work when the block is lifted
CREATE FUNCTION check_person_block() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  -- A card has no place, so there only a block everywhere counts
  IF blocked_at(NEW.person_id, (to_jsonb(NEW) ->> 'location_id')::bigint) THEN
    RAISE EXCEPTION 'The person is blocked'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_block  BEFORE INSERT ON issued_card            FOR EACH ROW EXECUTE FUNCTION check_person_block();
CREATE TRIGGER trg_block  BEFORE INSERT ON limited_access_request FOR EACH ROW EXECUTE FUNCTION check_person_block();
CREATE TRIGGER trg_block2 BEFORE UPDATE OF approved ON limited_access_request FOR EACH ROW
  WHEN (NEW.approved) EXECUTE FUNCTION check_person_block();

-- The rest are as before, but read the site's settings, zones and blocks
CREATE OR REPLACE FUNCTION add_visit(p_ref uuid, p_person bigint, p_new_id bigint, p_name_enc bytea, p_site bigint, p_host bigint,
  p_host_name_enc bytea, p_host_phone_enc bytea, p_host_email_enc bytea, p_guest_phone_enc bytea, p_guest_email_enc bytea,
  p_company_enc bytea, p_plate_enc bytea, p_plate_bidx bytea, p_key_id smallint, p_first date, p_last date, p_zones int[], p_pre boolean)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint; who bigint := p_person; today date := (now() AT TIME ZONE 'Europe/Stockholm')::date; longest int;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM location l JOIN location_type y ON y.id = l.type_id
                  WHERE l.id = p_site AND y.code = 'site' AND l.status = 1) THEN RAISE EXCEPTION 'Unknown site'; END IF;
  longest := (site_rules(p_site)).max_days;
  IF p_first IS NULL OR p_first NOT BETWEEN today AND today + 90 THEN
    RAISE EXCEPTION 'A visit starts today, or at most 90 days from now'; END IF;
  IF p_last IS NULL OR p_last - p_first + 1 NOT BETWEEN 1 AND longest THEN RAISE EXCEPTION 'A visit lasts 1 to % days', longest; END IF;
  IF COALESCE(cardinality(p_zones), 0) = 0 THEN RAISE EXCEPTION 'Choose at least one zone'; END IF;
  IF EXISTS (SELECT 1 FROM zone WHERE id = ANY (p_zones) AND is_parking) <> (p_plate_enc IS NOT NULL) THEN
    RAISE EXCEPTION 'Parking needs a number plate, and a number plate needs parking'; END IF;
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

CREATE OR REPLACE FUNCTION preregister_guest(p_ref uuid, p_person bigint, p_new_id bigint, p_name_enc bytea, p_site bigint,
  p_host_name_enc bytea, p_host_phone_enc bytea, p_host_email_enc bytea, p_guest_phone_enc bytea, p_guest_email_enc bytea,
  p_company_enc bytea, p_plate_enc bytea, p_plate_bidx bytea, p_key_id smallint, p_first date, p_last date)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := me(); d date := (now() AT TIME ZONE 'Europe/Stockholm')::date;
BEGIN
  IF u IS NULL OR NOT (site_rules(p_site)).host_preregister
     OR NOT EXISTS (SELECT 1 FROM employment WHERE person_id = u AND valid_from <= d AND (valid_to IS NULL OR valid_to >= d)) THEN
    RAISE EXCEPTION 'You cannot pre-register guests'; END IF;
  PERFORM pg_advisory_xact_lock(4714, (u % 2147483647)::int);          -- so the limit holds for two requests at once
  IF (SELECT count(*) FROM guest_visit WHERE registered_by = u AND preregistered AND created_at > now() - interval '1 day') >= 20 THEN
    RAISE EXCEPTION 'At most 20 guests a day. Ask the desk to register more'; END IF;
  IF p_person IS NOT NULL AND NOT EXISTS (SELECT 1 FROM guest_visit WHERE person_id = p_person AND host_person_id = u) THEN
    RAISE EXCEPTION 'No such guest'; END IF;
  RETURN add_visit(p_ref, p_person, p_new_id, p_name_enc, p_site, u, p_host_name_enc, p_host_phone_enc, p_host_email_enc,
    p_guest_phone_enc, p_guest_email_enc, p_company_enc, p_plate_enc, p_plate_bidx, p_key_id, p_first, p_last,
    ARRAY(SELECT id FROM zone WHERE (guest_default OR (is_parking AND p_plate_enc IS NOT NULL)) AND zone_used_at(id, p_site)), true);
END $$;

CREATE OR REPLACE FUNCTION scan_guest_ticket(p_code text) RETURNS bigint LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v bigint;
BEGIN
  SELECT id INTO v FROM guest_visit WHERE code = upper(p_code) AND may_guest('read', location_id);
  IF NOT FOUND THEN RAISE EXCEPTION 'No visit with this ticket at your site'; END IF;
  IF NOT (SELECT (site_rules(location_id)).guest_scan FROM guest_visit WHERE id = v) THEN
    RAISE EXCEPTION 'Checking guests in and out by scan is turned off'; END IF;
  RETURN v;
END $$;

CREATE OR REPLACE FUNCTION visit_to_check_out(p_qr text) RETURNS bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT v.id FROM issued_card c JOIN guest_visit v ON v.id = c.visit_id
   WHERE c.qr_ref = upper(p_qr) AND v.ended_at IS NULL
     AND with_guest(c)      -- also a card that has stopped, but must be given back
     AND (site_rules(v.location_id)).guest_scan AND may_guest('read', v.location_id);
$$;

CREATE OR REPLACE FUNCTION parking_allowed(p_visit bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((SELECT v.plate_bidx IS NOT NULL AND visit_status(v.id) = 'on_site' AND v.host_answer IS DISTINCT FROM 'denied'
     AND NOT blocked_at(v.person_id, v.location_id)
     AND EXISTS (SELECT 1 FROM access_right a JOIN zone z ON z.id = a.zone_id AND z.is_parking
                  WHERE a.person_id = v.person_id AND a.revoked_at IS NULL AND now() >= a.valid_from AND now() < a.valid_to)
    FROM guest_visit v WHERE v.id = p_visit), false);
$$;

CREATE OR REPLACE FUNCTION find_vehicle(p_plate_bidx bytea, p_site bigint DEFAULT NULL) RETURNS TABLE (site varchar, last_day date,
  may_park boolean, expected_today boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT l.name, (v.ends AT TIME ZONE 'Europe/Stockholm')::date - 1, parking_allowed(v.id),
         visit_status(v.id) = 'expected' AND v.first_day <= (now() AT TIME ZONE 'Europe/Stockholm')::date
         AND NOT blocked_at(v.person_id, v.location_id)
    FROM guest_visit v JOIN location l ON l.id = v.location_id
   WHERE v.plate_bidx = p_plate_bidx AND v.ended_at IS NULL AND (p_site IS NULL OR v.location_id = p_site)
   ORDER BY 3 DESC, 4 DESC, v.id DESC LIMIT 1;
$$;

-- The settings of the site the card is for (card_photo.sql)
CREATE OR REPLACE FUNCTION may_review_photo(p_photo bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((SELECT f.status = 'new' AND f.person_id <> me() AND may_person('photo', 'update', f.person_id)
       AND NOT (f.taken_by IS NOT DISTINCT FROM me() AND (h.held OR needs_second('card_order', h.site_id)))
       AND (NOT h.held OR is_full_admin_for(f.person_id))
    FROM person_photo f, LATERAL (SELECT COALESCE(bool_or(held), false) AS held, COALESCE(min(site_id), home_site(f.person_id)) AS site_id
                              FROM issued_card WHERE photo_id = f.id AND status = 'ordered') h
   WHERE f.id = p_photo), false);
$$;

CREATE OR REPLACE FUNCTION approve_card(p_card bigint, p_photo bigint DEFAULT NULL) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint; v guest_visit;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  u := need_card_right('card', 'update', c.person_id);       -- never your own card
  IF c.status <> 'ordered' THEN RAISE EXCEPTION 'Only an ordered card can be approved'; END IF;
  IF u = c.ordered_by AND needs_second(CASE WHEN c.visit_id IS NULL THEN 'card_order' ELSE 'guest' END, c.site_id) THEN
    RAISE EXCEPTION 'A second person must approve the card'; END IF;
  IF c.photo_id IS DISTINCT FROM p_photo AND EXISTS (SELECT 1 FROM person_photo WHERE id = c.photo_id AND status = 'new') THEN
    RAISE EXCEPTION 'The card has a new picture. Look at it before you approve'; END IF;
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
  IF may_review_photo(c.photo_id) THEN PERFORM store_photo(c.photo_id); END IF;    -- otherwise the picture waits for someone else
END $$;

------------------------------------------------------------------- Admins
-- An admin right names its place, and check_admin_right() already stops anyone from giving more than they have. Now an admin
-- of a site can also create and pause accounts: for people whose home is the site, and that work nowhere else.
CREATE FUNCTION may_account(p_account bigint, p_action text) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT may_everywhere('admin', p_action) OR EXISTS (
    SELECT 1 FROM admin_account a WHERE a.id = p_account AND a.kind = 'personal'
       AND may_person('admin', p_action, a.owner_id) AND NOT outranks_me(a.id, 'admin', p_action));
$$;
CREATE OR REPLACE FUNCTION add_admin_account(p_id bigint, p_actor_id bigint, p_code text, p_kind text, p_owner bigint, p_valid_to timestamptz)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT (may_everywhere('admin','create') OR (p_kind = 'personal' AND may_person('admin','create',p_owner))) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF p_owner = me() THEN RAISE EXCEPTION 'Nobody can create an admin account for themselves'; END IF;
  IF p_valid_to > now() + interval '365 days' THEN RAISE EXCEPTION 'An account lasts at most one year'; END IF;
  INSERT INTO admin_account (id, code, kind, owner_id, valid_to) VALUES (p_id, p_code, p_kind, p_owner, p_valid_to);
  INSERT INTO actor (id, kind, person_id, name, admin_account_id) VALUES (p_actor_id, 4, p_owner, p_code, p_id);
END $$;

CREATE OR REPLACE FUNCTION set_admin_account(p_id bigint, p_status text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a admin_account; maker bigint;
BEGIN
  IF NOT may_account(p_id, 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  SELECT * INTO a FROM admin_account WHERE id = p_id FOR UPDATE;
  IF a.id IS NULL OR a.status = 'closed' OR p_status NOT IN ('active','paused','closed') THEN
    RAISE EXCEPTION 'That change is not possible'; END IF;
  IF p_status = 'active' THEN
    SELECT person_id INTO maker FROM actor WHERE id = a.created_by;
    IF me() = a.owner_id OR (a.status = 'pending' AND me() IS NOT DISTINCT FROM maker) THEN
      RAISE EXCEPTION 'A second person must approve the account'; END IF;
  ELSE
    UPDATE admin_session SET ended_at = now() WHERE account_id = p_id AND ended_at IS NULL;
  END IF;
  UPDATE admin_account SET status = p_status,
         approved_by = CASE WHEN p_status = 'active' THEN me() ELSE approved_by END WHERE id = p_id;
END $$;
DROP POLICY p_read ON admin_account;
CREATE POLICY p_read ON admin_account FOR SELECT TO app_admin USING (id = my_account() OR may_account(id, 'read'));
DROP POLICY p_read ON admin_right;
CREATE POLICY p_read ON admin_right   FOR SELECT TO app_admin
  USING (account_id = my_account() OR may_give(role_id, location_id) OR may_at('admin', 'read', location_id));

------------------------------------------------------------- Log, per site
-- site is the public_ref of the site, like access_log.location_ref. Empty text = only admins of every site may read the
-- entry. NULL = written before this script, which the hash leaves out, so that the old part of the chain still checks.
ALTER TABLE security_event ADD site varchar(100);
CREATE OR REPLACE FUNCTION security_event_hash(e security_event) RETURNS text LANGUAGE sql STABLE
SET search_path = public, pg_temp AS $$
  SELECT encode(sha256(convert_to(concat_ws(chr(31), e.prev_hash, e.seq,
           to_char(e.at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
           e.category, e.event, e.result, e.who, e.ip, e.portal, e.detail, e.site), 'UTF8')), 'hex');
$$;
DROP FUNCTION log_security_event(text,text,text,text,text,text,text);
CREATE FUNCTION log_security_event(p_category text, p_event text, p_result text, p_who text,
  p_ip text DEFAULT '', p_portal text DEFAULT '', p_detail text DEFAULT '',
  p_place bigint DEFAULT NULL) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE e security_event; s security_log_state;
BEGIN
  SELECT * INTO s FROM security_log_state FOR UPDATE;             -- one at a time, so the numbers have no gaps
  e.seq := s.last_seq + 1;  e.prev_hash := s.last_hash;  e.at := clock_timestamp();
  e.category := p_category; e.result := p_result;        e.portal := COALESCE(p_portal, '');
  e.event  := left(regexp_replace(p_event, '[[:cntrl:]]', ' ', 'g'), 100);     -- one line, no forged separators
  e.who    := left(regexp_replace(COALESCE(NULLIF(p_who, ''), '-'), '[[:cntrl:]]', ' ', 'g'), 100);
  e.ip     := left(regexp_replace(COALESCE(p_ip, ''), '[[:cntrl:]]', ' ', 'g'), 45);
  e.detail := left(regexp_replace(COALESCE(p_detail, ''), '[[:cntrl:]]', ' ', 'g'), 500);
  e.site   := COALESCE((SELECT public_ref::text FROM location WHERE id = site_of(p_place)), '');
  e.hash := security_event_hash(e);
  INSERT INTO security_event VALUES (e.*);
  UPDATE security_log_state SET last_seq = e.seq, last_hash = e.hash;
  RETURN e.seq;
END $$;
DROP POLICY p_read ON security_event;
CREATE POLICY p_read ON security_event FOR SELECT TO app_admin USING (may_log(NULLIF(site, '')::uuid));

------------------------------------------------------------- E-mail per site
-- The site's own server is for the site's admins. The default is for admins of every site.
CREATE FUNCTION may_mail(p_action text, p_site bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN p_site IS NULL THEN may_everywhere('admin', p_action) ELSE may_at('admin', p_action, p_site) END;
$$;
DROP POLICY p_all ON smtp_server;
CREATE POLICY p_all  ON smtp_server FOR ALL    TO app_admin USING (may_mail('update', location_id));
DROP POLICY p_read ON mail_log;
CREATE POLICY p_read ON mail_log    FOR SELECT TO app_admin USING (may_mail('read', location_id));
CREATE OR REPLACE FUNCTION log_mail(p_kind text, p_status text, p_error text, p_site bigint, p_visit bigint DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s bigint := p_site;
BEGIN
  IF p_visit IS NOT NULL THEN
    SELECT location_id INTO s FROM guest_visit WHERE id = p_visit AND (host_person_id = me() OR may_guest('read', location_id));
    IF NOT FOUND THEN RAISE EXCEPTION 'Not allowed'; END IF;
    INSERT INTO guest_visit_mail VALUES (p_visit, p_kind, p_status) ON CONFLICT (visit_id, kind) DO UPDATE SET status = EXCLUDED.status;
  ELSIF p_kind <> 'test' OR NOT may_mail('update', p_site) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  INSERT INTO mail_log (kind, location_id, own_server, status, error)
  VALUES (p_kind, s, COALESCE((SELECT own FROM smtp_for(s)), false), p_status, p_error);
END $$;

-------------------------------- UUID, date, actor and history, as everywhere
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['site_policy','second_off_request','person_site_block'] LOOP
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

------------------------------------------------------------------ Row rules
ALTER TABLE site_policy       ENABLE ROW LEVEL SECURITY;
ALTER TABLE person_site_block ENABLE ROW LEVEL SECURITY;
ALTER TABLE second_off_request ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON second_off_request FOR SELECT TO app_admin
  USING (CASE WHEN location_id IS NULL THEN may_everywhere('admin', 'update') ELSE may_at('admin', 'update', location_id) END);
CREATE POLICY p_read ON site_policy       FOR SELECT TO app_user  USING (true);
CREATE POLICY p_read ON person_site_block FOR SELECT TO app_admin USING (may_at('access', 'read', location_id));
REVOKE ALL ON site_policy, second_off_request, person_site_block FROM PUBLIC;
GRANT SELECT ON site_policy TO app_user;                 -- all three tables are written only by the functions
GRANT SELECT ON second_off_request TO app_admin;
GRANT SELECT ON person_site_block TO app_admin;

REVOKE ALL ON FUNCTION site_of(bigint), site_rules(bigint,boolean), needs_second(text,bigint), set_site_policy(bigint,jsonb),
  ask_second_off(text,bigint,text,boolean), save_site_policy(bigint,jsonb,text), answer_second_off(bigint,boolean), check_person_block(),
  zone_used_at(int,bigint), add_zone(int,text,bigint,smallint,smallint,boolean), add_place(bigint,bigint,text,text,text,text,int),
  limited_zone(smallint,int,bigint), blocked_at(bigint,bigint), outranks_me(bigint,text,text), set_block(bigint,bigint,boolean,text),
  may_account(bigint,text), may_mail(text,bigint), log_security_event(text,text,text,text,text,text,text,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION site_of(bigint), site_rules(bigint,boolean) TO app_user;
GRANT EXECUTE ON FUNCTION set_site_policy(bigint,jsonb), answer_second_off(bigint,boolean), add_zone(int,text,bigint,smallint,smallint,boolean),
  add_place(bigint,bigint,text,text,text,text,int), set_block(bigint,bigint,boolean,text), may_account(bigint,text),
  may_mail(text,bigint) TO app_admin;                    -- the row rules above call the last two
GRANT EXECUTE ON FUNCTION log_security_event(text,text,text,text,text,text,text,bigint) TO app_user, app_sync, app_scan, app_api;
COMMIT;
