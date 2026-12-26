-- Documentation: site_staff.md
-- CENTRAL database: tells each site server who may sign in to its own admin site, and what doors and cards are called (PostgreSQL 15+)
-- Run after sites.sql, as the owner of the tables. The other side is site_admin.sql, in every site's own database.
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
               WHERE h.site_id = p_site AND h.door_ref = '00000000-0000-0000-0000-000000000000'));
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

REVOKE ALL ON FUNCTION site_staff(bigint), site_admin_data(bigint), fetch_package(bigint, bigint, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fetch_package(bigint, bigint, int) TO app_sync;
COMMIT;
