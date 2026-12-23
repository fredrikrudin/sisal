-- Documentation: cards_to_doors.md
-- CENTRAL database: sends valid cards to the sites, so doors check the card and not only the person (PostgreSQL 15+)
-- Run after card_scan.sql. Every site must have the new site_database.sql at the same time.
BEGIN;

-- As before, plus one row per valid card. Card rows use an all-zero door reference.
CREATE OR REPLACE FUNCTION prepare_site(p_site bigint) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; v bigint; n int;
BEGIN
  SELECT * INTO s FROM site_node WHERE id = p_site FOR UPDATE;
  IF s.id IS NULL OR NOT s.enabled THEN RAISE EXCEPTION 'Unknown or disabled site'; END IF;
  v := s.version + 1;
  WITH rights AS MATERIALIZED (
    SELECT d.source_ref, ap.public_ref AS door_ref, d.person_id, p.public_ref AS person_ref,
           d.valid_from, d.valid_to, d.min_factors, d.max_offline
      FROM door_right d
      JOIN access_point ap ON ap.id = d.access_point_id
      JOIN location_tree t ON t.descendant_id = ap.to_location_id AND t.ancestor_id = s.location_id
      JOIN person p ON p.id = d.person_id
     WHERE d.valid_to > now()
  ), want AS MATERIALIZED (
    SELECT source_ref, door_ref, jsonb_build_object('person', person_ref,
        'from', extract(epoch FROM valid_from), 'to', extract(epoch FROM valid_to),
        'factors', min_factors, 'offline', extract(epoch FROM max_offline)) AS row_data
      FROM rights
    UNION ALL
    SELECT k.public_ref, '00000000-0000-0000-0000-000000000000'::uuid, jsonb_build_object('card', true, 'person', p.public_ref,
        'from', extract(epoch FROM c.valid_from), 'to', extract(epoch FROM c.valid_to))
      FROM issued_card c JOIN credential k ON k.id = c.credential_id AND k.status = 1
      JOIN person p ON p.id = c.person_id
     WHERE c.status = 'active' AND c.valid_to > now()
       AND c.kind = 'id'                                        -- a driver permit opens no doors
       AND c.person_id IN (SELECT person_id FROM rights)        -- only people who can enter this site
  ), diff AS (
    INSERT INTO site_change
    SELECT p_site, v, COALESCE(w.source_ref, h.source_ref), COALESCE(w.door_ref, h.door_ref), w.row_data
      FROM want w FULL JOIN (SELECT * FROM site_state WHERE site_id = p_site) h
        ON h.source_ref = w.source_ref AND h.door_ref = w.door_ref
     WHERE w.row_data IS DISTINCT FROM h.row_data
    RETURNING 1)
  SELECT count(*) INTO n FROM diff;
  IF n = 0 THEN RETURN s.version; END IF;
  DELETE FROM site_state h USING site_change c WHERE h.site_id = p_site AND c.site_id = p_site
     AND c.version = v AND c.row_data IS NULL AND c.source_ref = h.source_ref AND c.door_ref = h.door_ref;
  INSERT INTO site_state SELECT site_id, source_ref, door_ref, row_data FROM site_change
   WHERE site_id = p_site AND version = v AND row_data IS NOT NULL
  ON CONFLICT (site_id, source_ref, door_ref) DO UPDATE SET row_data = EXCLUDED.row_data;
  UPDATE site_node SET version = v WHERE id = p_site;
  RETURN v;
END $$;

-- Lost and stolen cards go first in the queue, like blocks. A new card starts an ordinary sync.
CREATE FUNCTION queue_card() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE k text;
BEGIN
  k := CASE
    WHEN OLD.status = 'active' AND NEW.status = 'ended' AND NEW.end_reason IN ('lost','stolen') THEN 'block'
    WHEN OLD.status = 'active' AND NEW.status = 'ended' AND NEW.end_reason <> 'expired'         THEN 'revoke'
    WHEN NEW.status = 'active' AND NEW.valid_to < OLD.valid_to                                 THEN 'revoke'
    WHEN NEW.status = 'active' AND OLD.status <> 'active'                                      THEN 'update' END;
  IF k IS NOT NULL THEN PERFORM request_sync(id, k) FROM site_node WHERE enabled; END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_queue AFTER UPDATE OF status, valid_to ON issued_card FOR EACH ROW EXECUTE FUNCTION queue_card();
COMMIT;
