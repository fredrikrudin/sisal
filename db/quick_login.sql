-- Documentation: quick_login.md
-- CENTRAL database: quick login screens, where up to six issuers sign in with the QR code beside their name (PostgreSQL 15+)
-- Run after org_agreement.sql, as the owner of the tables.
--
-- An admin chooses the people and connects the computer. The database holds who is on which screen and a hash of the computer's
-- token. The QR codes live for seconds and stay in the application, and the sign-in itself goes through open_admin_session().
-- The same rules for the demo are in web/sisal_web/quick.py.
BEGIN;

CREATE TABLE quick_screen (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  location_id  bigint      NOT NULL REFERENCES location(id),     -- the site
  name         varchar(40) NOT NULL CHECK (length(trim(name)) >= 2),
  token_hash   bytea       UNIQUE CHECK (length(token_hash) = 32),    -- SHA-256 of the cookie in the connected computer
  connected_at timestamptz,
  ended_at     timestamptz,                                      -- deleted by an admin
  CHECK ((token_hash IS NULL) = (connected_at IS NULL)),
  CHECK (ended_at IS NULL OR token_hash IS NULL)
);
CREATE UNIQUE INDEX ux_quick_screen_name ON quick_screen (location_id, lower(name)) WHERE ended_at IS NULL;

CREATE TABLE quick_screen_person (
  screen_id  bigint   NOT NULL REFERENCES quick_screen(id),
  position   smallint NOT NULL CHECK (position BETWEEN 1 AND 6),      -- the place in the grid, row by row
  account_id bigint   NOT NULL REFERENCES admin_account(id),
  PRIMARY KEY (screen_id, position),
  UNIQUE (screen_id, account_id)
);

----------------------------------------------------------------- Who may do what
-- An issuer's own account that is in use at the site. Never a full admin: their name is not for a public desk.
CREATE FUNCTION may_be_on_screen(p_account bigint, p_site bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM admin_account a WHERE a.id = p_account AND a.kind = 'personal' AND a.status = 'active' AND now() < a.valid_to
                    AND NOT blocked_at(a.owner_id, p_site))
     AND EXISTS (SELECT 1 FROM active_rights(p_account) g JOIN location_tree t ON t.ancestor_id = g.location_id AND t.descendant_id = p_site)
     AND NOT EXISTS (SELECT 1 FROM active_rights(p_account) g JOIN data_role r ON r.id = g.role_id WHERE r.code <> 'issuer');
$$;

-- The screen, locked, if I may set up screens at its site
CREATE FUNCTION my_quick_screen(p_id bigint) RETURNS quick_screen LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s quick_screen;
BEGIN
  SELECT * INTO s FROM quick_screen WHERE id = p_id AND ended_at IS NULL FOR UPDATE;
  IF s.id IS NULL OR NOT may_at('admin', 'update', s.location_id) THEN RAISE EXCEPTION 'No such screen'; END IF;
  RETURN s;
END $$;

-- Add a screen (p_id empty) or change its name and people. It keeps its site. p_accounts is in the order of the grid.
CREATE FUNCTION save_quick_screen(p_id bigint, p_site bigint, p_name text, p_accounts bigint[]) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint := p_id; n int := COALESCE(cardinality(p_accounts), 0);
BEGIN
  IF p_id IS NOT NULL THEN p_site := (my_quick_screen(p_id)).location_id;
  ELSIF p_site IS NULL OR site_of(p_site) IS DISTINCT FROM p_site THEN RAISE EXCEPTION 'No such site';
  ELSIF NOT may_at('admin', 'update', p_site) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF n NOT BETWEEN 1 AND 6 OR n <> (SELECT count(DISTINCT x) FROM unnest(p_accounts) x) THEN RAISE EXCEPTION 'Choose 1 to 6 issuers'; END IF;
  IF EXISTS (SELECT 1 FROM unnest(p_accounts) x WHERE NOT may_be_on_screen(x, p_site)) THEN
    RAISE EXCEPTION 'Only issuers who work at the site can be on the screen'; END IF;
  IF p_id IS NULL THEN
    INSERT INTO quick_screen (location_id, name) VALUES (p_site, trim(p_name)) RETURNING id INTO i;
  ELSE
    UPDATE quick_screen SET name = trim(p_name) WHERE id = i;
    DELETE FROM quick_screen_person WHERE screen_id = i;
  END IF;
  INSERT INTO quick_screen_person (screen_id, position, account_id) SELECT i, o, x FROM unnest(p_accounts) WITH ORDINALITY AS u(x, o);
  RETURN i;
END $$;

-- Connect a computer. An earlier one is disconnected. An empty hash only disconnects.
CREATE FUNCTION connect_quick_screen(p_id bigint, p_token_hash bytea) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM my_quick_screen(p_id);
  UPDATE quick_screen SET token_hash = p_token_hash, connected_at = CASE WHEN p_token_hash IS NOT NULL THEN now() END WHERE id = p_id;
END $$;

CREATE FUNCTION end_quick_screen(p_id bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM my_quick_screen(p_id);
  UPDATE quick_screen SET ended_at = now(), token_hash = NULL, connected_at = NULL WHERE id = p_id;
END $$;

-- For the connected computer, before anyone has signed in: who is on its screen right now. The application asks again when a
-- code is made, scanned, approved and used, so a right that ends counts at once.
CREATE FUNCTION quick_screen_people(p_token_hash bytea) RETURNS TABLE (screen_id bigint, screen varchar, location_id bigint,
  account_id bigint, person_ref uuid, name_enc bytea, key_id smallint) LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT s.id, s.name, s.location_id, a.id, p.public_ref, p.name_enc, p.key_id::smallint
    FROM quick_screen s JOIN quick_screen_person q ON q.screen_id = s.id JOIN admin_account a ON a.id = q.account_id JOIN person p ON p.id = a.owner_id
   WHERE s.token_hash = p_token_hash AND may_be_on_screen(a.id, s.location_id) ORDER BY q.position;
$$;

-------------------------------- UUID, date, actor and history, as everywhere
ALTER TABLE quick_screen
  ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  ADD created_at timestamptz NOT NULL,
  ADD created_by bigint NOT NULL REFERENCES actor(id),
  ADD updated_at timestamptz,
  ADD updated_by bigint REFERENCES actor(id),
  ADD row_version int NOT NULL;
CREATE TRIGGER trg_stamp   BEFORE INSERT OR UPDATE ON quick_screen FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_history AFTER  INSERT OR UPDATE ON quick_screen FOR EACH ROW EXECUTE FUNCTION log_change();

------------------------------------------------------------------ Row rules
ALTER TABLE quick_screen        ENABLE ROW LEVEL SECURITY;
ALTER TABLE quick_screen_person ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON quick_screen        FOR SELECT TO app_admin USING (may_at('admin', 'update', location_id));
CREATE POLICY p_read ON quick_screen_person FOR SELECT TO app_admin USING (EXISTS (SELECT 1 FROM quick_screen s WHERE s.id = screen_id));
REVOKE ALL ON quick_screen, quick_screen_person FROM PUBLIC;
GRANT SELECT (id, location_id, name, connected_at, ended_at, public_ref, created_at, created_by, updated_at, updated_by, row_version)
  ON quick_screen TO app_admin;                                  -- not the hash. Written only by the functions
GRANT SELECT ON quick_screen_person TO app_admin;

REVOKE ALL ON FUNCTION may_be_on_screen(bigint,bigint), my_quick_screen(bigint), save_quick_screen(bigint,bigint,text,bigint[]),
  connect_quick_screen(bigint,bytea), end_quick_screen(bigint), quick_screen_people(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION save_quick_screen(bigint,bigint,text,bigint[]), connect_quick_screen(bigint,bytea), end_quick_screen(bigint),
  quick_screen_people(bytea) TO app_admin;
COMMIT;
