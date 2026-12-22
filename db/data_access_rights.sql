-- Documentation: data_access_rights.md
-- Who may see and change data: role hierarchy + site scope (PostgreSQL 15 or later)
-- Run after id06_data.sql, as the owner of the tables.
-- Applications log in as a role that is a member of app_user, never as the owner.
BEGIN;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN CREATE ROLE app_user NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_sync') THEN CREATE ROLE app_sync NOLOGIN; END IF;
END $$;

--------------------------------------------------------- Classes, roles, grants
CREATE TABLE data_class (
  code        varchar(20)  PRIMARY KEY,
  description varchar(200) NOT NULL
);
INSERT INTO data_class VALUES
  ('basic','Name, card status, home site'), ('access','Access rights to zones and places'),
  ('service','Roles in digital services'),  ('id06','ID06 cards and training'),
  ('identity','Personnummer'),              ('clearance','Clearance and checks'),
  ('log','Access log and change history');

CREATE TABLE data_role (
  id           smallint PRIMARY KEY,
  code         varchar(30)  NOT NULL UNIQUE,
  name         varchar(100) NOT NULL,
  can_delegate boolean      NOT NULL DEFAULT false,  -- may give roles below its own
  two_person   boolean      NOT NULL DEFAULT false,  -- a second person must confirm
  max_days     int          NOT NULL CHECK (max_days > 0)
);

CREATE TABLE data_role_inclusion (                   -- the hierarchy
  role_id     smallint NOT NULL REFERENCES data_role(id),
  includes_id smallint NOT NULL REFERENCES data_role(id),
  PRIMARY KEY (role_id, includes_id)
);

CREATE TABLE data_role_permission (
  role_id    smallint    NOT NULL REFERENCES data_role(id),
  class_code varchar(20) NOT NULL REFERENCES data_class(code),
  action     varchar(6)  NOT NULL CHECK (action IN ('read','create','update')),
  PRIMARY KEY (role_id, class_code, action)
);

CREATE TABLE data_grant (                            -- one row per site, or one higher up
  id          bigint PRIMARY KEY,
  person_id   bigint      NOT NULL REFERENCES person(id),
  role_id     smallint    NOT NULL REFERENCES data_role(id),
  location_id bigint      NOT NULL REFERENCES location(id),  -- covers everything below it
  valid_from  timestamptz NOT NULL,
  valid_to    timestamptz NOT NULL,
  approved_by bigint      REFERENCES person(id),
  approved_at timestamptz,
  revoked_at  timestamptz,
  CHECK (valid_to > valid_from)
);
CREATE INDEX ix_data_grant_person ON data_grant (person_id) WHERE revoked_at IS NULL;

CREATE TABLE person_location (                       -- home site(s) of a person
  person_id   bigint NOT NULL REFERENCES person(id),
  location_id bigint NOT NULL REFERENCES location(id),
  PRIMARY KEY (person_id, location_id)
);
CREATE INDEX ix_person_location ON person_location (location_id);

CREATE TABLE sensitive_read_log (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor_ref  uuid         NOT NULL,
  person_ref uuid         NOT NULL,
  class_code varchar(20)  NOT NULL,
  reason     varchar(200) NOT NULL,
  read_at    timestamptz  NOT NULL DEFAULT now()
);

------------------------------------------------------------ Who may do what
CREATE FUNCTION me() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT person_id FROM actor WHERE id = NULLIF(current_setting('app.actor_id', true), '')::bigint;
$$;

CREATE FUNCTION effective_data_roles(p_role smallint) RETURNS SETOF smallint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  WITH RECURSIVE r(id) AS (SELECT p_role UNION
    SELECT i.includes_id FROM data_role_inclusion i JOIN r ON r.id = i.role_id)
  SELECT id FROM r;
$$;

CREATE FUNCTION active_grants(p_person bigint) RETURNS SETOF data_grant
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT g.* FROM data_grant g JOIN data_role r ON r.id = g.role_id
   WHERE g.person_id = p_person AND g.revoked_at IS NULL
     AND now() >= g.valid_from AND now() < g.valid_to
     AND (NOT r.two_person OR g.approved_by IS NOT NULL);
$$;

-- Places where the current user may do this
CREATE FUNCTION my_scopes(p_class text, p_action text) RETURNS SETOF bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT DISTINCT g.location_id FROM active_grants(me()) g
   WHERE EXISTS (SELECT 1 FROM data_role_permission p
                  WHERE p.role_id IN (SELECT effective_data_roles(g.role_id))
                    AND p.class_code = p_class AND p.action = p_action);
$$;

CREATE FUNCTION may_at(p_class text, p_action text, p_location bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM location_tree t
                  WHERE t.descendant_id = p_location AND t.ancestor_id IN (SELECT my_scopes(p_class, p_action)));
$$;

-- Also true for a right given higher up that applies inside my site (reading only)
CREATE FUNCTION may_see_right_at(p_location bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT may_at('access','read',p_location) OR EXISTS (
    SELECT 1 FROM location_tree t
     WHERE t.ancestor_id = p_location AND t.descendant_id IN (SELECT my_scopes('access','read')));
$$;

CREATE FUNCTION may_everywhere(p_class text, p_action text) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM location WHERE parent_id IS NULL)
     AND NOT EXISTS (SELECT 1 FROM location WHERE parent_id IS NULL
                      AND id NOT IN (SELECT my_scopes(p_class, p_action)));
$$;

-- Sensitive classes follow the home site only. Basic data can also be seen
-- where the person has a valid access right.
CREATE FUNCTION may_person(p_class text, p_action text, p_person bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM person_location pl JOIN location_tree t ON t.descendant_id = pl.location_id
                  WHERE pl.person_id = p_person AND t.ancestor_id IN (SELECT my_scopes(p_class, p_action)))
      OR (p_class = 'basic' AND p_action = 'read' AND EXISTS (
          SELECT 1 FROM access_right ar JOIN location_tree t
              ON (t.descendant_id = ar.location_id AND t.ancestor_id   IN (SELECT my_scopes('basic','read')))
              OR (t.ancestor_id   = ar.location_id AND t.descendant_id IN (SELECT my_scopes('basic','read')))
           WHERE ar.person_id = p_person AND ar.revoked_at IS NULL AND now() < ar.valid_to));
$$;

CREATE FUNCTION is_unplaced(p_person bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT NOT EXISTS (SELECT 1 FROM person_location WHERE person_id = p_person);
$$;

-- You may give a role only if it is below your own, inside your own place
CREATE FUNCTION may_delegate(p_person bigint, p_role smallint, p_location bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM active_grants(p_person) g
      JOIN data_role r     ON r.id = g.role_id AND r.can_delegate
      JOIN location_tree t ON t.ancestor_id = g.location_id AND t.descendant_id = p_location
     WHERE p_role <> g.role_id AND p_role IN (SELECT effective_data_roles(g.role_id)));
$$;

------------------------------------------------------------------ Safeguards
CREATE FUNCTION check_data_inclusion() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  LOCK TABLE data_role_inclusion IN SHARE ROW EXCLUSIVE MODE;
  IF NEW.role_id IN (SELECT effective_data_roles(NEW.includes_id)) THEN
    RAISE EXCEPTION 'Roles cannot include each other in a circle';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON data_role_inclusion
  FOR EACH ROW EXECUTE FUNCTION check_data_inclusion();

CREATE FUNCTION check_data_grant() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d int; giver bigint; u bigint := me();   -- empty for the owner's setup and system jobs
BEGIN
  SELECT max_days INTO d FROM data_role WHERE id = NEW.role_id;
  IF NEW.valid_to > NEW.valid_from + make_interval(days => d) THEN
    RAISE EXCEPTION 'This role can be given for at most % days', d;
  END IF;
  IF TG_OP = 'INSERT' THEN
    IF u IS NOT NULL THEN
      IF NEW.person_id = u THEN RAISE EXCEPTION 'Nobody can give a role to themselves'; END IF;
      IF NOT may_delegate(u, NEW.role_id, NEW.location_id) THEN
        RAISE EXCEPTION 'You can only give roles below your own, within your own place'; END IF;
      IF NEW.approved_by IS NOT NULL THEN
        RAISE EXCEPTION 'Someone else must confirm the role afterwards'; END IF;
    END IF;
    RETURN NEW;
  END IF;
  IF (NEW.person_id, NEW.role_id, NEW.location_id, NEW.valid_from) IS DISTINCT FROM
     (OLD.person_id, OLD.role_id, OLD.location_id, OLD.valid_from) OR NEW.valid_to > OLD.valid_to
     OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NULL) THEN
    RAISE EXCEPTION 'A role can only be confirmed, shortened or revoked';
  END IF;
  IF NEW.approved_by IS DISTINCT FROM OLD.approved_by AND u IS NOT NULL THEN
    SELECT person_id INTO giver FROM actor WHERE id = OLD.created_by;
    IF OLD.approved_by IS NOT NULL OR NEW.approved_by IS DISTINCT FROM u THEN
      RAISE EXCEPTION 'You can only confirm as yourself, and only once'; END IF;
    IF u = NEW.person_id OR u = giver THEN
      RAISE EXCEPTION 'The person who gives or receives the role cannot confirm it'; END IF;
    IF NOT may_delegate(u, NEW.role_id, NEW.location_id) THEN
      RAISE EXCEPTION 'You are not allowed to confirm this role'; END IF;
    NEW.approved_at := now();
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON data_grant
  FOR EACH ROW EXECUTE FUNCTION check_data_grant();

-- Personnummer is only available here: with a reason, and always logged
CREATE FUNCTION read_personnummer(p_person bigint, p_reason text)
RETURNS TABLE (pnr_enc bytea, key_id smallint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF length(trim(COALESCE(p_reason, ''))) < 5 THEN RAISE EXCEPTION 'A reason is required'; END IF;
  IF NOT may_person('identity','read',p_person) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  INSERT INTO sensitive_read_log (actor_ref, person_ref, class_code, reason)
  SELECT a.public_ref, p.public_ref, 'identity', p_reason FROM actor a, person p
   WHERE a.id = current_setting('app.actor_id')::bigint AND p.id = p_person;
  RETURN QUERY SELECT p.pnr_enc, p.key_id FROM person p WHERE p.id = p_person;
END $$;

-------------------------------- Same UUID, date, actor and history columns
DO $$
DECLARE t text; f record;
BEGIN
  FOREACH t IN ARRAY ARRAY['data_role','data_role_inclusion','data_role_permission',
                           'data_grant','person_location'] LOOP
    EXECUTE format('ALTER TABLE %I
      ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
      ADD created_at timestamptz NOT NULL,
      ADD created_by bigint NOT NULL REFERENCES actor(id),
      ADD updated_at timestamptz,
      ADD updated_by bigint REFERENCES actor(id),
      ADD row_version int NOT NULL', t);
    EXECUTE format('CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE
      ON %I FOR EACH ROW EXECUTE FUNCTION stamp_row()', t);
    EXECUTE format('CREATE TRIGGER trg_history AFTER INSERT OR UPDATE
      ON %I FOR EACH ROW EXECUTE FUNCTION log_change()', t);
  END LOOP;
  -- Checks must see every row, or they could miss e.g. a role conflict at another site
  FOR f IN SELECT p.oid::regprocedure AS sig FROM pg_proc p
            WHERE p.pronamespace = 'public'::regnamespace AND p.prorettype = 'trigger'::regtype
              AND pg_has_role(current_user, p.proowner, 'USAGE') LOOP
    EXECUTE format('ALTER FUNCTION %s SECURITY DEFINER SET search_path = public, pg_temp', f.sig);
  END LOOP;
END $$;

-- The door sync asks for everyone's rights, so only that login may use it
ALTER FUNCTION has_access(bigint, bigint, timestamptz) SECURITY DEFINER SET search_path = public, pg_temp;
REVOKE ALL ON FUNCTION has_access(bigint, bigint, timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION has_access(bigint, bigint, timestamptz) TO app_sync;
REVOKE ALL ON FUNCTION active_grants(bigint), may_delegate(bigint, smallint, bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION read_personnummer(bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION read_personnummer(bigint, text) TO app_user;

CREATE FUNCTION may_give(p_role smallint, p_location bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT may_delegate(me(), p_role, p_location);
$$;
CREATE FUNCTION may_log(p_location_ref uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN p_location_ref IS NULL THEN may_everywhere('log','read')
    ELSE may_at('log','read',(SELECT id FROM location WHERE public_ref = p_location_ref)) END;
$$;

-- Views follow the rights of the person asking, not of the owner
ALTER VIEW current_access          SET (security_invoker = true);
ALTER VIEW current_conflicts       SET (security_invoker = true);
ALTER VIEW monthly_cost_per_center SET (security_invoker = true);
ALTER VIEW id06_expiring           SET (security_invoker = true);

------------------------------------------ Row rules. No rule = no rows, no DELETE
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['person','person_location','access_right','service_access','id06_card',
      'id06_training','person_clearance','person_check','access_log','change_history',
      'sensitive_read_log','data_grant'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['id06_card','id06_training','person_clearance','person_check'] LOOP
    EXECUTE format('CREATE POLICY p_read ON %I FOR SELECT TO app_user USING (may_person(%L,''read'',person_id))',
      t, CASE WHEN t LIKE 'id06%' THEN 'id06' ELSE 'clearance' END);
    EXECUTE format('CREATE POLICY p_add ON %I FOR INSERT TO app_user WITH CHECK (may_person(%L,''create'',person_id))',
      t, CASE WHEN t LIKE 'id06%' THEN 'id06' ELSE 'clearance' END);
    EXECUTE format('CREATE POLICY p_edit ON %I FOR UPDATE TO app_user USING (may_person(%L,''update'',person_id))',
      t, CASE WHEN t LIKE 'id06%' THEN 'id06' ELSE 'clearance' END);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE ON %I TO app_user', t);
  END LOOP;
END $$;

CREATE POLICY p_read ON person FOR SELECT TO app_user USING (id = me() OR may_person('basic','read',id));
CREATE POLICY p_add  ON person FOR INSERT TO app_user WITH CHECK (EXISTS (SELECT my_scopes('basic','create')));
CREATE POLICY p_edit ON person FOR UPDATE TO app_user USING (may_person('basic','update',id));

CREATE POLICY p_read ON person_location FOR SELECT TO app_user USING (person_id = me() OR may_person('basic','read',person_id));
-- A site cannot pull in someone from another site just to see their data
CREATE POLICY p_add  ON person_location FOR INSERT TO app_user WITH CHECK (
  (may_at('basic','create',location_id) AND is_unplaced(person_id)) OR may_person('basic','update',person_id));

CREATE POLICY p_read ON access_right FOR SELECT TO app_user USING (person_id = me() OR may_see_right_at(location_id));
CREATE POLICY p_add  ON access_right FOR INSERT TO app_user WITH CHECK (
  person_id <> me() AND may_at('access','create',location_id) AND may_person('basic','read',person_id));
CREATE POLICY p_edit ON access_right FOR UPDATE TO app_user
  USING (may_at('access','update',location_id)) WITH CHECK (person_id <> me() AND may_at('access','update',location_id));

CREATE POLICY p_read ON service_access FOR SELECT TO app_user USING (person_id = me() OR may_person('service','read',person_id));
CREATE POLICY p_add  ON service_access FOR INSERT TO app_user WITH CHECK (person_id <> me() AND may_person('service','create',person_id));
CREATE POLICY p_edit ON service_access FOR UPDATE TO app_user USING (person_id <> me() AND may_person('service','update',person_id));

CREATE POLICY p_read ON access_log         FOR SELECT TO app_user USING (may_log(location_ref));
CREATE POLICY p_read ON change_history     FOR SELECT TO app_user USING (may_everywhere('log','read'));
CREATE POLICY p_read ON sensitive_read_log FOR SELECT TO app_user USING (may_everywhere('log','read'));

CREATE POLICY p_read ON data_grant FOR SELECT TO app_user USING (person_id = me() OR may_give(role_id, location_id));
CREATE POLICY p_add  ON data_grant FOR INSERT TO app_user WITH CHECK (may_give(role_id, location_id));
CREATE POLICY p_edit ON data_grant FOR UPDATE TO app_user USING (may_give(role_id, location_id));

GRANT INSERT, UPDATE ON person TO app_user;
GRANT SELECT, INSERT ON person_location TO app_user;
GRANT SELECT, INSERT, UPDATE ON access_right, service_access, data_grant TO app_user;
GRANT SELECT ON access_log, change_history, sensitive_read_log TO app_user;
GRANT SELECT ON current_access, current_conflicts, monthly_cost_per_center, id06_expiring TO app_user;
GRANT SELECT ON location, location_type, location_tree, location_zone, access_point, zone,
  service, service_type, service_role, role_inclusion, role_conflict, cost_center, organisation,
  data_class, data_role, data_role_inclusion, data_role_permission TO app_user;

-- Every column of person except personnummer
DO $$
BEGIN
  EXECUTE (SELECT format('GRANT SELECT (%s) ON person TO app_user', string_agg(quote_ident(attname), ', '))
             FROM pg_attribute WHERE attrelid = 'person'::regclass AND attnum > 0
              AND NOT attisdropped AND attname NOT LIKE 'pnr\_%');
END $$;

COMMIT;
