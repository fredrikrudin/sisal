-- Documentation: site_staff.md
-- CENTRAL database: tells each site server who may sign in to its own admin site, and what doors and cards are called. The cards for
-- visitors that a site may hand out while central cannot be reached, and the review of them afterwards (PostgreSQL 15+)
-- Run after site_attach.sql, as the owner of the tables. The other side is site_admin.sql and site_visitors.sql, in every site's own database.
BEGIN;

-- Who may work at a site when central cannot be reached: the people who already may do it here, and nobody else.
--   admin    may change access at the whole site
--   issuer   may stop cards at the whole site
-- A right to only a part of the site, or an account of another kind than personal, gives nothing there.
CREATE FUNCTION site_staff(p_site bigint) RETURNS TABLE (staff_ref uuid, person_ref uuid, username text, role text, valid_to timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  WITH may AS (
    SELECT a.id, a.owner_id, a.code, LEAST(g.valid_to, a.valid_to) AS until,
           EXISTS (SELECT 1 FROM data_role_permission p WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                    AND p.class_code = 'access' AND p.action = 'update') AS is_admin,
           EXISTS (SELECT 1 FROM data_role_permission p WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                    AND p.class_code = 'card' AND p.action = 'update') AS is_issuer
      FROM site_node s
      JOIN location_tree t ON t.descendant_id = s.location_id
      JOIN admin_account a ON a.kind = 'personal' AND a.status = 'active' AND now() < a.valid_to
      CROSS JOIN LATERAL active_rights(a.id) g
     WHERE s.id = p_site AND g.location_id = t.ancestor_id AND NOT blocked_at(a.owner_id, s.location_id)
  )
  -- One row per account: the higher role, for as long as that role lasts
  SELECT DISTINCT ON (m.id) ac.public_ref, p.public_ref, m.code::text, CASE WHEN m.is_admin THEN 'admin' ELSE 'issuer' END, m.until
    FROM may m JOIN person p ON p.id = m.owner_id JOIN admin_account ac ON ac.id = m.id
   WHERE m.is_admin OR m.is_issuer
   ORDER BY m.id, m.is_admin DESC, m.until DESC;
$$;

------------------------------------------------------------- Visitor cards for when central cannot be reached
-- Blank cards that are made in advance and locked in at the site. Such a card opens nothing until local staff have tied it to a visitor,
-- and then only common areas, for 12 hours (site_visitors.sql). A retired card is not sent any more, so it stops at the next sync.
CREATE TABLE site_visitor_card (
  card_ref    uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
  location_id bigint      NOT NULL REFERENCES location(id),
  card_no     varchar(20) NOT NULL UNIQUE CHECK (card_no ~ '^[0-9A-Z-]{3,20}$'),
  qr_ref      varchar(24) NOT NULL UNIQUE CHECK (qr_ref ~ '^[0-9A-F]{24}$'),
  added_by    bigint      NOT NULL REFERENCES person(id),
  added_at    timestamptz NOT NULL DEFAULT now(),
  retired_by  bigint      REFERENCES person(id),
  retired_at  timestamptz,
  CHECK ((retired_by IS NULL) = (retired_at IS NULL))
);
CREATE INDEX ix_site_visitor_card ON site_visitor_card (location_id) WHERE retired_at IS NULL;

-- What a site did by itself, for an admin to look through. The site's word: central could not check anything at the time.
CREATE TABLE site_visit (
  visit_ref   uuid         PRIMARY KEY,               -- made at the site. The door log there has it instead of a person
  site_id     bigint       NOT NULL REFERENCES site_node(id),
  card_ref    uuid         NOT NULL REFERENCES site_visitor_card(card_ref),
  name_enc    bytea        NOT NULL,                  -- the visitor
  host_enc    bytea        NOT NULL,                  -- whom they visited
  key_id      smallint     NOT NULL,
  made_by     varchar(100) NOT NULL,                  -- usernames, as the site knows them
  approved_by varchar(100),                           -- empty = no second person was needed
  valid_from  timestamptz  NOT NULL,
  valid_to    timestamptz  NOT NULL,
  ended_at    timestamptz,
  returned    boolean,                                -- false = the card was not handed back
  received_at timestamptz  NOT NULL DEFAULT now(),
  reviewed_by bigint       REFERENCES person(id),
  reviewed_at timestamptz,
  in_order    boolean,                                -- the answer of the review
  note        varchar(200),
  CHECK (valid_to > valid_from),
  CHECK ((ended_at IS NULL) = (returned IS NULL)),
  CHECK (num_nonnulls(reviewed_by, reviewed_at, in_order) IN (0, 3)),
  CHECK (in_order IS NOT false OR note IS NOT NULL)
);
CREATE INDEX ix_site_visit ON site_visit (site_id, valid_from);

-- An admin of the whole site. Issuers may use the cards at the site, but not decide how many there are, or review.
CREATE FUNCTION need_site_admin(p_location bigint) RETURNS bigint LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF p_location IS NULL OR site_of(p_location) IS DISTINCT FROM p_location OR NOT may_at('access', 'update', p_location)
     OR NOT may_at('guest', 'update', p_location) THEN RAISE EXCEPTION 'No right to decide about visitor cards at this site'; END IF;
  RETURN me();
END $$;

CREATE FUNCTION add_visitor_card(p_location bigint, p_card_no text, p_qr_ref text) RETURNS uuid LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_site_admin(p_location); r uuid;
BEGIN
  IF EXISTS (SELECT 1 FROM issued_card WHERE card_no = p_card_no OR qr_ref = p_qr_ref) THEN RAISE EXCEPTION 'The card number is in use'; END IF;
  IF (SELECT count(*) FROM site_visitor_card WHERE location_id = p_location AND retired_at IS NULL) >= 50 THEN
    RAISE EXCEPTION 'A site has at most 50 visitor cards'; END IF;
  INSERT INTO site_visitor_card (location_id, card_no, qr_ref, added_by) VALUES (p_location, p_card_no, p_qr_ref, u) RETURNING card_ref INTO r;
  PERFORM log_security_event('change', 'visitor card for offline use added', 'ok', 'person:' || u, p_detail => p_card_no, p_place => p_location);
  RETURN r;
END $$;

CREATE FUNCTION retire_visitor_card(p_card uuid) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k site_visitor_card; u bigint;
BEGIN
  SELECT * INTO k FROM site_visitor_card WHERE card_ref = p_card FOR UPDATE;
  u := need_site_admin(k.location_id);
  IF k.retired_at IS NOT NULL THEN RAISE EXCEPTION 'The card has already been retired'; END IF;
  UPDATE site_visitor_card SET retired_by = u, retired_at = now() WHERE card_ref = p_card;
  PERFORM request_sync(id, 'revoke') FROM site_node WHERE enabled AND location_id = k.location_id;
  PERFORM log_security_event('change', 'visitor card for offline use retired', 'ok', 'person:' || u, p_detail => k.card_no, p_place => k.location_id);
END $$;

-- What the site may hand out, who there may do it, and the doors that a guest may open without anything being decided for them:
-- those to zones that every pre-registered guest gets, that need the card only, and that are not high security.
CREATE FUNCTION site_visitor_data(p_site bigint) RETURNS jsonb LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT jsonb_build_object(
    'issuers', (site_rules(s.location_id)).issuer_guests, 'second', needs_second('guest', s.location_id),
    'cards', (SELECT COALESCE(jsonb_agg(jsonb_build_object('ref', k.card_ref, 'card_no', k.card_no, 'qr_ref', k.qr_ref)), '[]')
                FROM site_visitor_card k WHERE k.location_id = s.location_id AND k.retired_at IS NULL),
    'doors', (SELECT COALESCE(jsonb_agg(jsonb_build_object('ref', d.public_ref, 'offline', extract(epoch FROM z.max_offline))), '[]')
                FROM location_tree t JOIN access_point d ON d.to_location_id = t.descendant_id AND d.status = 1
                JOIN LATERAL (SELECT min(x.max_offline) AS max_offline FROM location_zone lz JOIN zone x ON x.id = lz.zone_id WHERE lz.location_id = d.to_location_id
                              HAVING bool_or(x.guest_default) AND NOT bool_or(x.explicit_only) AND max(x.min_factors) = 1) z ON true
               WHERE t.ancestor_id = s.location_id
                 AND NOT EXISTS (SELECT 1 FROM location_tree a JOIN location l ON l.id = a.ancestor_id WHERE a.descendant_id = d.to_location_id AND l.status <> 1)))
    FROM site_node s WHERE s.id = p_site;
$$;

-- One visit from a site, after the application has checked the signature and encrypted the names. It comes once when the card is
-- handed out and once when the visit has ended. What has been reviewed can still get its end, but nothing else changes.
CREATE FUNCTION save_site_visit(p_site bigint, p_ref uuid, p_card uuid, p_name bytea, p_host bytea, p_key smallint, p_made_by text, p_approved_by text,
                                p_from timestamptz, p_to timestamptz, p_ended timestamptz, p_returned boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; k site_visitor_card; old site_visit;
BEGIN
  SELECT * INTO s FROM site_node WHERE id = p_site AND enabled;
  SELECT * INTO k FROM site_visitor_card WHERE card_ref = p_card AND location_id = s.location_id;
  IF k.card_ref IS NULL THEN RAISE EXCEPTION 'Not a visitor card of this site'; END IF;
  SELECT * INTO old FROM site_visit WHERE visit_ref = p_ref FOR UPDATE;
  IF old.visit_ref IS NULL THEN
    INSERT INTO site_visit (visit_ref, site_id, card_ref, name_enc, host_enc, key_id, made_by, approved_by, valid_from, valid_to, ended_at, returned)
    VALUES (p_ref, p_site, p_card, p_name, p_host, p_key, p_made_by, p_approved_by, p_from, p_to, p_ended, p_returned);
    PERFORM log_security_event('change', 'visitor card handed out while offline', 'ok', 'site:' || s.code, p_detail => k.card_no || ', by ' || p_made_by, p_place => s.location_id);
  ELSIF old.site_id <> p_site OR old.card_ref <> p_card THEN RAISE EXCEPTION 'The visit belongs to another site or card';
  ELSIF old.ended_at IS NULL AND p_ended IS NOT NULL THEN
    UPDATE site_visit SET ended_at = p_ended, returned = p_returned WHERE visit_ref = p_ref;
  ELSE RETURN;
  END IF;
  IF p_returned = false THEN
    PERFORM log_security_event('change', 'visitor card not handed back', 'failed', 'site:' || s.code, p_detail => k.card_no, p_place => s.location_id);
  END IF;
END $$;

-- Someone who made or approved the visit cannot also say that it was in order
CREATE FUNCTION review_site_visit(p_ref uuid, p_in_order boolean, p_note text DEFAULT NULL) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v site_visit; l bigint; u bigint; n text := NULLIF(trim(p_note), '');
BEGIN
  SELECT * INTO v FROM site_visit WHERE visit_ref = p_ref FOR UPDATE;
  SELECT location_id INTO l FROM site_node WHERE id = v.site_id;
  u := need_site_admin(l);
  IF v.reviewed_at IS NOT NULL THEN RAISE EXCEPTION 'The visit has already been reviewed'; END IF;
  IF EXISTS (SELECT 1 FROM admin_account WHERE owner_id = u AND code IN (v.made_by, v.approved_by)) THEN
    RAISE EXCEPTION 'Someone else must review a visit that you made or approved'; END IF;
  IF p_in_order IS NULL OR (NOT p_in_order AND length(COALESCE(n, '')) < 5) THEN RAISE EXCEPTION 'Say what was not in order'; END IF;
  UPDATE site_visit SET reviewed_by = u, reviewed_at = now(), in_order = p_in_order, note = left(n, 200) WHERE visit_ref = p_ref;
  PERFORM log_security_event('change', 'offline visit reviewed', CASE WHEN p_in_order THEN 'ok' ELSE 'failed' END, 'person:' || u, p_detail => p_ref::text, p_place => l);
END $$;

-- 30 days after the visit, as for other guests. The log says if nobody had reviewed it.
CREATE FUNCTION delete_old_site_visits() RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v record; n int := 0;
BEGIN
  FOR v IN DELETE FROM site_visit x USING site_node s WHERE s.id = x.site_id AND COALESCE(x.ended_at, x.valid_to) + interval '30 days' <= now()
           RETURNING x.visit_ref, x.reviewed_at, s.location_id LOOP
    n := n + 1;
    IF v.reviewed_at IS NULL THEN
      PERFORM log_security_event('change', 'offline visit deleted without a review', 'failed', 'system', p_detail => v.visit_ref::text, p_place => v.location_id);
    END IF;
  END LOOP;
  RETURN n;
END $$;

ALTER TABLE site_visitor_card ENABLE ROW LEVEL SECURITY;
ALTER TABLE site_visit        ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON site_visitor_card FOR SELECT TO app_admin USING (may_guest('read', location_id));
CREATE POLICY p_read ON site_visit        FOR SELECT TO app_admin USING (EXISTS (SELECT 1 FROM site_visitor_card k WHERE k.card_ref = site_visit.card_ref));      -- as the cards
REVOKE ALL ON site_visitor_card, site_visit FROM PUBLIC;
GRANT SELECT ON site_visitor_card, site_visit TO app_admin;

-- Everything the admin site needs beside the rights and the cards. Always the whole list, so that a name that is gone here is
-- also gone there. Card numbers and the QR reference, but no names of people: the site can do its work without them.
CREATE FUNCTION site_admin_data(p_site bigint) RETURNS jsonb LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT jsonb_build_object(
    'staff', (SELECT COALESCE(jsonb_agg(jsonb_build_object('ref', f.staff_ref, 'person', f.person_ref, 'username', f.username,
                                                           'role', f.role, 'to', extract(epoch FROM f.valid_to))), '[]') FROM site_staff(p_site) f),
    'doors', (SELECT COALESCE(jsonb_agg(jsonb_build_object('ref', d.public_ref, 'name', d.name, 'place', l.name)), '[]')
                FROM site_node s JOIN location_tree t ON t.ancestor_id = s.location_id
                JOIN access_point d ON d.to_location_id = t.descendant_id JOIN location l ON l.id = d.to_location_id WHERE s.id = p_site),
    'cards', (SELECT COALESCE(jsonb_agg(jsonb_build_object('ref', k.public_ref, 'card_no', c.card_no, 'qr_ref', c.qr_ref)), '[]')
                FROM site_state h JOIN credential k ON k.public_ref = h.source_ref JOIN issued_card c ON c.credential_id = k.id
               WHERE h.site_id = p_site AND h.door_ref = '00000000-0000-0000-0000-000000000000'),
    'visitors', site_visitor_data(p_site));
$$;

-- fetch_package() as before, with one more key: site_admin. Only the site's own answer may carry it, so it is not in anything
-- that is sent before the site is active.
ALTER FUNCTION fetch_package(bigint, bigint, int) RENAME TO fetch_rights;
REVOKE EXECUTE ON FUNCTION fetch_rights(bigint, bigint, int) FROM app_sync;
CREATE FUNCTION fetch_package(p_site bigint, p_since bigint, p_term int) RETURNS jsonb LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE p jsonb := fetch_rights(p_site, p_since, p_term);        -- first: it also brings site_state up to date
BEGIN
  RETURN p || jsonb_build_object('site_admin', site_admin_data(p_site));
END $$;

-- Someone who loses an admin right, or whose account is closed, should not keep it at a site until the next ordinary sync
CREATE FUNCTION queue_staff() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN PERFORM request_sync(id, 'revoke') FROM site_node WHERE enabled; RETURN NULL; END $$;
CREATE TRIGGER trg_queue_staff AFTER UPDATE OF revoked_at, valid_to ON admin_right FOR EACH ROW
  WHEN ((NEW.revoked_at IS NOT NULL AND OLD.revoked_at IS NULL) OR NEW.valid_to < OLD.valid_to) EXECUTE FUNCTION queue_staff();
CREATE TRIGGER trg_queue_staff AFTER UPDATE OF status, valid_to ON admin_account FOR EACH ROW
  WHEN ((OLD.status = 'active' AND NEW.status <> 'active') OR NEW.valid_to < OLD.valid_to) EXECUTE FUNCTION queue_staff();

REVOKE ALL ON FUNCTION site_staff(bigint), site_admin_data(bigint), site_visitor_data(bigint), need_site_admin(bigint), fetch_package(bigint, bigint, int),
  add_visitor_card(bigint, text, text), retire_visitor_card(uuid), review_site_visit(uuid, boolean, text), delete_old_site_visits(),
  save_site_visit(bigint, uuid, uuid, bytea, bytea, smallint, text, text, timestamptz, timestamptz, timestamptz, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION add_visitor_card(bigint, text, text), retire_visitor_card(uuid), review_site_visit(uuid, boolean, text) TO app_admin;
GRANT EXECUTE ON FUNCTION fetch_package(bigint, bigint, int), delete_old_site_visits(),
  save_site_visit(bigint, uuid, uuid, bytea, bytea, smallint, text, text, timestamptz, timestamptz, timestamptz, boolean) TO app_sync;
COMMIT;
