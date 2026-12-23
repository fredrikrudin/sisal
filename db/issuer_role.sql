-- Documentation: issuer_role.md
-- CENTRAL database: the issuer role (guard or helpdesk) and second-approver settings (PostgreSQL 15+)
-- Run after keys_and_certificates.sql, as the owner of the tables. Set app.actor_id first:
-- the role rows are stamped and logged like every other row.
--
-- An issuer issues and reissues ID cards and gives access to everyday zones (public areas and
-- parking). An issuer cannot create a person, see a personnummer, block anyone, read the log,
-- give any other zone, or handle their own card or access. Whether a second person must approve
-- is a setting (approval_policy), on by default.
BEGIN;

---------------------------------------------------- Second approver, as settings
CREATE TABLE approval_policy (
  code            varchar(30)  PRIMARY KEY,
  second_approver boolean      NOT NULL,
  description     varchar(200) NOT NULL
);

CREATE FUNCTION needs_second(p_code text) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((SELECT second_approver FROM approval_policy WHERE code = p_code), true);   -- unknown = safe
$$;

CREATE FUNCTION set_approval_policy(p_code text, p_on boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_everywhere('admin', 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  UPDATE approval_policy SET second_approver = p_on WHERE code = p_code;
  IF NOT FOUND THEN RAISE EXCEPTION 'Unknown setting'; END IF;
END $$;

------------------------------------------- Zones a role may give (zone limits)
-- A role with rows here gives access only to these zones. Roles without rows are not limited.
CREATE TABLE data_role_zone (
  role_id smallint NOT NULL REFERENCES data_role(id),
  zone_id int      NOT NULL REFERENCES zone(id),
  PRIMARY KEY (role_id, zone_id)
);

-- May I give access to this zone at this place? With p_direct, a zone-limited right counts only
-- when no second person is needed; without it (asking for a second approver) it always counts.
CREATE FUNCTION may_give_zone(p_zone int, p_location bigint, p_direct boolean) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM active_rights(my_account()) g
      JOIN location_tree t ON t.ancestor_id = g.location_id AND t.descendant_id = p_location
     WHERE EXISTS (SELECT 1 FROM data_role_permission p
                    WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                      AND p.class_code = 'access' AND p.action = 'create')
       AND (NOT EXISTS (SELECT 1 FROM data_role_zone z WHERE z.role_id = g.role_id)
            OR (EXISTS (SELECT 1 FROM data_role_zone z WHERE z.role_id = g.role_id AND z.zone_id = p_zone)
                AND (NOT p_direct OR NOT needs_second('limited_access')))));
$$;

-- Writing access rights now also respects zone limits and the setting
DROP POLICY p_add ON access_right;
CREATE POLICY p_add ON access_right FOR INSERT TO app_user WITH CHECK (
  person_id <> me() AND may_give_zone(zone_id, location_id, true) AND may_person('basic','read',person_id));
DROP POLICY p_edit ON access_right;
CREATE POLICY p_edit ON access_right FOR UPDATE TO app_user
  USING (may_at('access','update',location_id))
  WITH CHECK (person_id <> me() AND may_at('access','update',location_id) AND may_give_zone(zone_id, location_id, true));

------------------------------ Access asked for by an issuer, until someone else approves
CREATE TABLE limited_access_request (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person_id    bigint      NOT NULL REFERENCES person(id),
  zone_id      int         NOT NULL REFERENCES zone(id),
  location_id  bigint      NOT NULL REFERENCES location(id),
  days         int         NOT NULL CHECK (days BETWEEN 1 AND 365),
  requested_by bigint      NOT NULL REFERENCES person(id),
  requested_at timestamptz NOT NULL DEFAULT now(),
  decided_by   bigint      REFERENCES person(id),
  decided_at   timestamptz,
  approved     boolean,
  CHECK (person_id <> requested_by),
  CHECK (decided_by <> requested_by AND decided_by <> person_id)
);
ALTER TABLE limited_access_request ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON limited_access_request FROM PUBLIC;
CREATE POLICY p_read ON limited_access_request FOR SELECT TO app_user
  USING (requested_by = me() OR may_give_zone(zone_id, location_id, false));
GRANT SELECT ON limited_access_request TO app_user;

-- Access that an issuer asks for never outlasts the person's ID card. Empty when there is no such card.
CREATE FUNCTION id_card_until(p_person bigint) RETURNS timestamptz LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT max(valid_to) FROM issued_card WHERE person_id = p_person AND kind = 'id' AND status <> 'ended' AND valid_to > now();
$$;

CREATE FUNCTION request_limited_access(p_person bigint, p_zone int, p_location bigint, p_days int) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint;
BEGIN
  IF me() IS NULL OR p_person = me() THEN RAISE EXCEPTION 'Nobody can give access to themselves'; END IF;
  IF NOT may_give_zone(p_zone, p_location, false) OR NOT may_person('basic', 'read', p_person) THEN
    RAISE EXCEPTION 'Not allowed'; END IF;
  IF id_card_until(p_person) IS NULL THEN RAISE EXCEPTION 'Issue a card first. Access from an issuer ends with the card'; END IF;
  INSERT INTO limited_access_request (person_id, zone_id, location_id, days, requested_by)
  VALUES (p_person, p_zone, p_location, p_days, me()) RETURNING id INTO i;
  RETURN i;
END $$;

-- Another person decides: another issuer for the same zone and place, or an admin.
-- Adjust the INSERT if your access_right has more required columns.
CREATE FUNCTION decide_limited_access(p_id bigint, p_ok boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE q limited_access_request;
BEGIN
  SELECT * INTO q FROM limited_access_request WHERE id = p_id FOR UPDATE;
  IF q.id IS NULL OR q.decided_at IS NOT NULL THEN RAISE EXCEPTION 'No such open request'; END IF;
  IF me() IN (q.requested_by, q.person_id) THEN RAISE EXCEPTION 'A second person must approve'; END IF;
  IF NOT may_give_zone(q.zone_id, q.location_id, false) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  UPDATE limited_access_request SET decided_by = me(), decided_at = now(), approved = p_ok WHERE id = p_id;
  IF p_ok THEN
    IF id_card_until(q.person_id) IS NULL THEN RAISE EXCEPTION 'The person has no card any more'; END IF;
    INSERT INTO access_right (person_id, zone_id, location_id, valid_from, valid_to, approved_by)
    VALUES (q.person_id, q.zone_id, q.location_id, now(), LEAST(now() + make_interval(days => q.days), id_card_until(q.person_id)),
            current_setting('app.actor_id')::bigint);        -- the approver, also in access_log
  END IF;
END $$;

------------------------------------------------- Card orders follow the setting
-- Reissue = end_card(old, 'lost' or 'stolen') at once, then order_card(). A damaged or renewed
-- card keeps working until the new one is handed over (hand_over_card ends it).
-- The fixed rule in the table gives way to the setting. approve_card() is the only way to approve.
ALTER TABLE issued_card DROP CONSTRAINT card_two_person;
CREATE OR REPLACE FUNCTION approve_card(p_card bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  u := need_card_right('card', 'update', c.person_id);       -- never your own card
  IF c.status <> 'ordered' THEN RAISE EXCEPTION 'Only an ordered card can be approved'; END IF;
  IF u = c.ordered_by AND needs_second('card_order') THEN RAISE EXCEPTION 'A second person must approve the card'; END IF;
  UPDATE issued_card SET status = 'approved', approved_by = u WHERE id = p_card;
END $$;

------------------------------------------------------------------ The role
INSERT INTO data_role (id, code, name, can_delegate, two_person, max_days)
  SELECT COALESCE(max(id), 0) + 1, 'issuer', 'Issuer (guard or helpdesk)', false, true, 365 FROM data_role;
-- No ('basic','create'): an issuer cannot create a person. No identity, clearance, log or admin classes.
INSERT INTO data_role_permission (role_id, class_code, action)
  SELECT r.id, x.c, x.a FROM data_role r,
    (VALUES ('basic','read'), ('photo','read'), ('photo','create'),
            ('card','read'), ('card','create'), ('card','update'),
            ('access','read'), ('access','create')) AS x(c, a)
   WHERE r.code = 'issuer';
-- Then choose the zones, for example:
--   INSERT INTO data_role_zone (role_id, zone_id)
--     SELECT r.id, z.id FROM data_role r, zone z WHERE r.code = 'issuer' AND z.name IN ('Common areas', 'Parking');
-- and give the role per site with admin_right, as any other role (two_person: someone confirms it).

-------------------------------- UUID, date, actor and history, as everywhere
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['approval_policy','data_role_zone'] LOOP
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

INSERT INTO approval_policy (code, second_approver, description) VALUES
  ('card_order',     true, 'Another person approves every card order, first card or reissue'),
  ('limited_access', true, 'Another person approves access given by a zone-limited role, such as issuer');

REVOKE ALL ON approval_policy, data_role_zone FROM PUBLIC;
GRANT SELECT ON approval_policy, data_role_zone TO app_user;
REVOKE ALL ON FUNCTION needs_second(text), set_approval_policy(text,boolean), may_give_zone(int,bigint,boolean),
  request_limited_access(bigint,int,bigint,int), decide_limited_access(bigint,boolean), id_card_until(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION set_approval_policy(text,boolean), request_limited_access(bigint,int,bigint,int),
  decide_limited_access(bigint,boolean) TO app_admin;
GRANT EXECUTE ON FUNCTION may_give_zone(int,bigint,boolean) TO app_user;      -- the row rules above call it
COMMIT;
