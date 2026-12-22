-- Documentation: sync_roles_and_priorities.md
-- CENTRAL database: primary/standby, sync priorities and adding sites (PostgreSQL 15+)
-- Run after access_groups_and_site_sync.sql, as the owner of the tables.
-- Set the server's own name in postgresql.conf, which is not replicated:  sisal.node = 'central-1'
BEGIN;

INSERT INTO data_class VALUES ('sync','Sites, sync priorities and which central server is primary');

------------------------------------------------------ Who is in charge
CREATE TABLE central_node (
  id         smallint PRIMARY KEY,
  code       varchar(30) NOT NULL UNIQUE,          -- same as sisal.node on that server
  public_key bytea       NOT NULL,                 -- every site must know this in advance
  takeover_order smallint NOT NULL UNIQUE,         -- who should take over first
  enabled    boolean     NOT NULL DEFAULT true
);
-- Each change of primary gets a higher term. Sites refuse packages from an older term.
CREATE TABLE central_term (
  term         int PRIMARY KEY CHECK (term > 0),
  node_id      smallint     NOT NULL REFERENCES central_node(id),
  reason       varchar(200) NOT NULL,
  requested_by bigint       REFERENCES person(id),
  approved_by  bigint       REFERENCES person(id),
  started_at   timestamptz,                        -- empty = not yet approved
  CHECK (approved_by <> requested_by)
);
CREATE FUNCTION current_term() RETURNS central_term LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT * FROM central_term WHERE started_at IS NOT NULL ORDER BY term DESC LIMIT 1;
$$;
CREATE FUNCTION need_sync_right(p_action text) RETURNS bigint LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF me() IS NULL OR NOT may_everywhere('sync', p_action) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  RETURN me();
END $$;

CREATE FUNCTION request_primary(p_node text, p_reason text) RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE t int; u bigint := need_sync_right('update');
BEGIN
  LOCK TABLE central_term IN SHARE ROW EXCLUSIVE MODE;
  IF p_node IS NOT DISTINCT FROM (SELECT code FROM central_node WHERE id = (current_term()).node_id) THEN
    RAISE EXCEPTION 'That server is already primary'; END IF;
  INSERT INTO central_term (term, node_id, reason, requested_by)
  SELECT (SELECT COALESCE(max(term), 0) + 1 FROM central_term), id, p_reason, u
    FROM central_node WHERE code = p_node AND enabled RETURNING term INTO t;
  IF t IS NULL THEN RAISE EXCEPTION 'Unknown or disabled server'; END IF;
  RETURN t;
END $$;
CREATE FUNCTION approve_primary(p_term int) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r central_term; u bigint := need_sync_right('update');
BEGIN
  LOCK TABLE central_term IN SHARE ROW EXCLUSIVE MODE;
  SELECT * INTO r FROM central_term WHERE term = p_term;
  IF r.term IS NULL OR r.started_at IS NOT NULL OR r.term <> (SELECT max(term) FROM central_term) THEN
    RAISE EXCEPTION 'Only the latest open request can be approved'; END IF;
  IF u = r.requested_by THEN RAISE EXCEPTION 'A second person must approve'; END IF;
  UPDATE central_term SET approved_by = u, started_at = now() WHERE term = p_term;
END $$;

------------------------------------------------------------ Adding sites
ALTER TABLE site_node
  ADD priority smallint    NOT NULL DEFAULT 5 CHECK (priority BETWEEN 1 AND 9),   -- 1 = first
  ADD status   varchar(8)  NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending','active','paused','retired')),
  ADD added_by bigint      REFERENCES person(id);
UPDATE site_node SET status = 'active' WHERE enabled;

CREATE TABLE site_admin_log (
  id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  site_id  bigint       NOT NULL REFERENCES site_node(id),
  person_id bigint      NOT NULL REFERENCES person(id),
  action   varchar(30)  NOT NULL,
  detail   varchar(200),
  at       timestamptz  NOT NULL DEFAULT now()
);

CREATE FUNCTION check_site_node() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF NEW.location_id <> OLD.location_id THEN RAISE EXCEPTION 'A site cannot change place'; END IF;
    IF OLD.status = 'retired' AND NEW.status <> 'retired' THEN RAISE EXCEPTION 'A retired site cannot return'; END IF;
  END IF;
  IF NEW.status <> 'retired' THEN
    PERFORM pg_advisory_xact_lock(4712);
    IF EXISTS (SELECT 1 FROM site_node s JOIN location_tree t
                 ON (t.ancestor_id = s.location_id AND t.descendant_id = NEW.location_id)
                 OR (t.descendant_id = s.location_id AND t.ancestor_id = NEW.location_id)
                WHERE s.id <> NEW.id AND s.status <> 'retired') THEN
      RAISE EXCEPTION 'The place overlaps another site; every door must belong to one site'; END IF;
  END IF;
  NEW.enabled := NEW.status = 'active';
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE OF location_id, status, enabled ON site_node
  FOR EACH ROW EXECUTE FUNCTION check_site_node();

CREATE FUNCTION add_site(p_id bigint, p_location bigint, p_public_key bytea, p_priority int DEFAULT 5)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_sync_right('create');
BEGIN
  INSERT INTO site_node (id, location_id, public_key, priority, status, added_by)
  VALUES (p_id, p_location, p_public_key, p_priority, 'pending', u);
  INSERT INTO site_admin_log (site_id, person_id, action) VALUES (p_id, u, 'added');
END $$;

------------------------------------------------------- What goes first
CREATE TABLE sync_kind (
  code       varchar(10) PRIMARY KEY,
  send_order smallint    NOT NULL UNIQUE CHECK (send_order BETWEEN 1 AND 9),
  max_wait   interval    NOT NULL,                 -- after this it passes everything but blocks
  CHECK ((code = 'block') = (send_order = 1))      -- blocks are always first
);
INSERT INTO sync_kind VALUES ('block',1,'0'), ('revoke',2,'1 minute'),
                             ('full',3,'10 minutes'), ('update',4,'15 minutes');

CREATE TABLE sync_job (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  site_id      bigint      NOT NULL REFERENCES site_node(id),
  kind         varchar(10) NOT NULL REFERENCES sync_kind(code),
  requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  started_at   timestamptz,
  done_at      timestamptz,
  attempts     int         NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX ux_job_waiting ON sync_job (site_id) WHERE started_at IS NULL AND done_at IS NULL;

-- One waiting job per site. A more urgent reason raises it instead of adding another.
CREATE FUNCTION request_sync(p_site bigint, p_kind text DEFAULT 'update') RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  INSERT INTO sync_job (site_id, kind) SELECT id, p_kind FROM site_node WHERE id = p_site AND enabled
  ON CONFLICT (site_id) WHERE started_at IS NULL AND done_at IS NULL DO UPDATE SET kind = EXCLUDED.kind
   WHERE (SELECT send_order FROM sync_kind WHERE code = EXCLUDED.kind)
       < (SELECT send_order FROM sync_kind WHERE code = sync_job.kind);
$$;

-- Next job: blocks, then anything that has waited too long, then kind, then site priority
CREATE FUNCTION next_sync_job() RETURNS TABLE (job_id bigint, site_id bigint, kind text) LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE sync_job j SET started_at = clock_timestamp(), attempts = j.attempts + 1
   WHERE j.id = (SELECT q.id FROM sync_job q JOIN sync_kind k ON k.code = q.kind
                   JOIN site_node s ON s.id = q.site_id AND s.enabled
                  WHERE q.done_at IS NULL
                    AND (q.started_at IS NULL OR q.started_at < clock_timestamp() - interval '2 minutes')
                  ORDER BY (k.send_order = 1) DESC,
                           (clock_timestamp() - q.requested_at > k.max_wait) DESC,
                           k.send_order, s.priority, q.requested_at, q.id
                  LIMIT 1 FOR UPDATE OF q SKIP LOCKED)
  RETURNING j.id, j.site_id, j.kind::text;
$$;
CREATE FUNCTION finish_sync_job(p_job bigint) RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE sync_job SET done_at = clock_timestamp() WHERE id = p_job AND started_at IS NOT NULL AND done_at IS NULL;
$$;

CREATE FUNCTION set_site(p_site bigint, p_status text, p_priority int, p_reason text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; u bigint := need_sync_right('update');
BEGIN
  SELECT * INTO s FROM site_node WHERE id = p_site FOR UPDATE;
  IF s.id IS NULL THEN RAISE EXCEPTION 'Unknown site'; END IF;
  IF p_status = 'pending' AND s.status <> 'pending' THEN RAISE EXCEPTION 'A site cannot go back to pending'; END IF;
  IF s.status = 'pending' AND p_status = 'active' AND s.added_by IS NOT DISTINCT FROM u THEN
    RAISE EXCEPTION 'A second person must approve a new site'; END IF;
  UPDATE site_node SET status = p_status, priority = p_priority WHERE id = p_site;
  INSERT INTO site_admin_log (site_id, person_id, action, detail)
  VALUES (p_site, u, p_status || ', priority ' || p_priority, p_reason);
  IF p_status = 'active' AND s.status <> 'active' THEN PERFORM request_sync(p_site, 'full'); END IF;
END $$;

-- Taking something away starts a sync by itself. New rights wait until a site asks.
CREATE FUNCTION queue_revocation() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF (OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL) OR NEW.valid_to < OLD.valid_to THEN
    PERFORM request_sync(id, 'revoke') FROM site_node WHERE enabled;
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_queue AFTER UPDATE ON access_right        FOR EACH ROW EXECUTE FUNCTION queue_revocation();
CREATE TRIGGER trg_queue AFTER UPDATE ON access_group_member FOR EACH ROW EXECUTE FUNCTION queue_revocation();

CREATE FUNCTION queue_block() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN PERFORM request_sync(id, 'block') FROM site_node WHERE enabled; RETURN NULL; END $$;
CREATE TRIGGER trg_queue AFTER INSERT ON person_block FOR EACH ROW EXECUTE FUNCTION queue_block();

------------------------------------- Packages now carry the term of the primary
DROP FUNCTION fetch_package(bigint, bigint);
CREATE FUNCTION fetch_package(p_site bigint, p_since bigint, p_term int) RETURNS jsonb LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v bigint; c jsonb; r uuid; t central_term := current_term(); whole boolean;
BEGIN
  IF t.term IS NULL OR current_setting('sisal.node', true) IS DISTINCT FROM
     (SELECT code FROM central_node WHERE id = t.node_id AND enabled) THEN
    RAISE EXCEPTION 'This server is not primary'; END IF;
  v := prepare_site(p_site);
  whole := p_since = 0 OR p_term IS DISTINCT FROM t.term;      -- new site or new primary: send everything
  IF NOT whole AND (p_since < 0 OR p_since > v) THEN RAISE EXCEPTION 'The site is ahead of central: investigate'; END IF;
  SELECT l.public_ref INTO r FROM site_node s JOIN location l ON l.id = s.location_id WHERE s.id = p_site;
  SELECT COALESCE(jsonb_agg(jsonb_build_object('source', x.source_ref, 'door', x.door_ref, 'row', x.row_data)), '[]') INTO c
    FROM (SELECT a.source_ref, a.door_ref, a.row_data FROM site_state a WHERE whole AND a.site_id = p_site
          UNION ALL
          SELECT * FROM (SELECT DISTINCT ON (b.source_ref, b.door_ref) b.source_ref, b.door_ref, b.row_data
                  FROM site_change b WHERE NOT whole AND b.site_id = p_site AND b.version > p_since
                 ORDER BY b.source_ref, b.door_ref, b.version DESC) d) x;
  UPDATE site_node SET fetched_to = CASE WHEN whole THEN 0 ELSE p_since END, fetched_at = now() WHERE id = p_site;
  RETURN jsonb_build_object('site', r, 'node', (SELECT code FROM central_node WHERE id = t.node_id),
    'term', t.term, 'full', whole, 'since', p_since, 'version', v,
    'made_at', extract(epoch FROM clock_timestamp()), 'changes', c);
END $$;

REVOKE ALL ON FUNCTION fetch_package(bigint,bigint,int), request_sync(bigint,text), next_sync_job(), finish_sync_job(bigint),
  add_site(bigint,bigint,bytea,int), set_site(bigint,text,int,text), request_primary(text,text), approve_primary(int),
  need_sync_right(text), current_term() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fetch_package(bigint,bigint,int), request_sync(bigint,text), next_sync_job(), finish_sync_job(bigint) TO app_sync;
GRANT EXECUTE ON FUNCTION add_site(bigint,bigint,bytea,int), set_site(bigint,text,int,text),
  request_primary(text,text), approve_primary(int) TO app_user;
COMMIT;

-- First setup, as owner:
--   INSERT INTO central_node VALUES (1,'central-1','\x...',1), (2,'central-2','\x...',2);
--   INSERT INTO central_term (term, node_id, reason, started_at) VALUES (1, 1, 'first setup', now());
