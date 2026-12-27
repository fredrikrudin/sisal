-- Documentation: site_visitors.md
-- SITE database: visitor cards that local staff hand out while central cannot be reached (PostgreSQL 13+)
-- Run after site_admin.sql in every site's own database, as the owner of the tables. The other side is in site_staff.sql.
--
-- The only thing here that opens doors without central. So: only blank cards that central prepared for this site, only doors that central
-- says are for every guest, only while there is no contact, for 12 hours, and everything goes to central afterwards for review.
BEGIN;

------------------------------------------------------------- From central, replaced by every package
CREATE TABLE visitor_card (card_ref uuid PRIMARY KEY, card_no varchar(20) NOT NULL, qr_ref varchar(24) NOT NULL);
CREATE TABLE visitor_door (door_ref uuid PRIMARY KEY, max_offline interval NOT NULL);
CREATE TABLE visitor_rule (
  one     boolean PRIMARY KEY DEFAULT true CHECK (one),
  issuers boolean NOT NULL,                          -- issuers may do this, and not only admins
  second  boolean NOT NULL                           -- another person must approve. Both are central's settings for guests
);

------------------------------------------------------------- Made here
CREATE TABLE visit (
  visit_ref   uuid         PRIMARY KEY DEFAULT gen_random_uuid(),     -- in the door log instead of a person
  card_ref    uuid         NOT NULL,                 -- no foreign key: central may retire the card
  card_no     varchar(20)  NOT NULL,
  name        varchar(60),                           -- the visitor, and whom they visit. Emptied when central has everything
  host        varchar(60),
  made_by     varchar(100) NOT NULL,
  made_person uuid         NOT NULL,
  made_at     timestamptz  NOT NULL DEFAULT clock_timestamp(),
  approved_by varchar(100),                          -- empty while waiting, or when no second person is needed
  valid_from  timestamptz,                           -- empty = not approved yet, and then the card opens nothing
  valid_to    timestamptz,
  ended_at    timestamptz,
  returned    boolean,                               -- false = the card is missing, and is not used again
  rev         smallint     NOT NULL DEFAULT 1,       -- goes up with every change that central must know about
  sent_rev    smallint     NOT NULL DEFAULT 0,
  CHECK ((valid_from IS NULL) = (valid_to IS NULL)),
  CHECK (valid_to <= valid_from + interval '12 hours'),
  CHECK ((ended_at IS NULL) = (returned IS NULL))
);
CREATE UNIQUE INDEX ux_visit_open ON visit (card_ref) WHERE ended_at IS NULL;        -- one visitor at a time
CREATE INDEX ix_visit_card ON visit (card_ref, returned);

-- Who may do this, and only when central cannot. Back in contact, a guest is registered in central, where the person is checked.
CREATE FUNCTION need_visit_staff(p_by uuid) RETURNS staff LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_staff(p_by, false); r visitor_rule; c jsonb := site_connection();
BEGIN
  SELECT * INTO r FROM visitor_rule;
  IF r.one IS NULL THEN RAISE EXCEPTION 'Central SISAL has not prepared any visitor cards for this site'; END IF;
  IF s.role <> 'admin' AND NOT r.issuers THEN RAISE EXCEPTION 'Issuers may not register visitors at this site. Ask an admin'; END IF;
  IF (c->>'state' IN ('offline','down')) IS NOT TRUE THEN RAISE EXCEPTION 'Central SISAL can be reached. Register the guest there'; END IF;
  IF (c->>'clock_ok')::boolean IS NOT TRUE THEN RAISE EXCEPTION 'The clock of this server is wrong. Set it right first'; END IF;
  RETURN s;
END $$;

CREATE FUNCTION need_text(p_text text, p_what text) RETURNS text LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE t text := trim(regexp_replace(COALESCE(p_text, ''), '[[:cntrl:][:space:]]+', ' ', 'g'));
BEGIN
  IF length(t) NOT BETWEEN 2 AND 60 THEN RAISE EXCEPTION '%', p_what || ', 2 to 60 characters'; END IF;
  RETURN t;
END $$;

-- p_informed: staff showed the visitor how their details are used, looked at an ID document, and the visitor agreed
CREATE FUNCTION register_visit(p_by uuid, p_card uuid, p_name text, p_host text, p_informed boolean) RETURNS uuid LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_visit_staff(p_by); k visitor_card; v visit; two boolean := (SELECT second FROM visitor_rule);
  t timestamptz := clock_timestamp();                 -- read once: two readings differ, and then the visit is longer than 12 hours
BEGIN
  SELECT * INTO k FROM visitor_card WHERE card_ref = p_card FOR UPDATE;
  IF k.card_ref IS NULL THEN RAISE EXCEPTION 'That is not one of the visitor cards of this site'; END IF;
  IF EXISTS (SELECT 1 FROM visit WHERE card_ref = p_card AND (ended_at IS NULL OR NOT returned)) THEN
    RAISE EXCEPTION 'The card is in use or missing. Take another one'; END IF;
  IF p_informed IS NOT TRUE THEN RAISE EXCEPTION 'Check the visitor''s ID, and tell them how their details are used'; END IF;
  INSERT INTO visit (card_ref, card_no, name, host, made_by, made_person, valid_from, valid_to)
  VALUES (k.card_ref, k.card_no, need_text(p_name, 'Write the visitor''s name'), need_text(p_host, 'Write who they visit'), s.username, s.person_ref,
          CASE WHEN NOT two THEN t END, CASE WHEN NOT two THEN t + interval '12 hours' END) RETURNING * INTO v;
  PERFORM add_staff_event(s.username, CASE WHEN two THEN 'visitor registered, waits for approval' ELSE 'visitor card handed out' END, k.card_no || ', visit ' || v.visit_ref);
  RETURN v.visit_ref;
END $$;

-- The second person. The 12 hours start now, not when the first one wrote it down
CREATE FUNCTION approve_visit(p_by uuid, p_visit uuid) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_visit_staff(p_by); v visit; t timestamptz := clock_timestamp();
BEGIN
  SELECT * INTO v FROM visit WHERE visit_ref = p_visit AND ended_at IS NULL AND valid_from IS NULL FOR UPDATE;
  IF v.visit_ref IS NULL THEN RAISE EXCEPTION 'The visit does not wait for approval'; END IF;
  IF v.made_person = s.person_ref THEN RAISE EXCEPTION 'Someone else must approve what you registered'; END IF;
  IF v.made_at < t - interval '1 hour' THEN RAISE EXCEPTION 'It is more than an hour old. Cancel it and register the visitor again'; END IF;
  UPDATE visit SET approved_by = s.username, valid_from = t, valid_to = t + interval '12 hours' WHERE visit_ref = p_visit;
  PERFORM add_staff_event(s.username, 'visitor card handed out', v.card_no || ', visit ' || v.visit_ref);
END $$;

-- The card is back, or missing. Also after the contact has come back, and for a visit that was never approved. Takes access away at once
CREATE FUNCTION end_visit(p_by uuid, p_visit uuid, p_returned boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s staff := need_staff(p_by, false); v visit;
BEGIN
  IF p_returned IS NULL THEN RAISE EXCEPTION 'Say whether the card was handed back'; END IF;
  UPDATE visit SET ended_at = clock_timestamp(), returned = p_returned, rev = rev + 1 WHERE visit_ref = p_visit AND ended_at IS NULL RETURNING * INTO v;
  IF v.visit_ref IS NULL THEN RAISE EXCEPTION 'The visit has already ended'; END IF;
  -- Never approved: it opened nothing, so central has nothing to review
  IF v.valid_from IS NULL THEN UPDATE visit SET name = NULL, host = NULL WHERE visit_ref = p_visit; END IF;
  PERFORM add_staff_event(s.username, CASE WHEN p_returned THEN 'visit ended' ELSE 'visit ended, card missing' END, v.card_no || ', visit ' || v.visit_ref);
END $$;

------------------------------------------------------------- To central, by the site program
-- What central has not heard of, at most five at a time, since a message may have 8 KB
CREATE FUNCTION visits_to_send() RETURNS jsonb LANGUAGE sql STABLE AS $$
  SELECT COALESCE(jsonb_agg(jsonb_build_object('ref', visit_ref, 'rev', rev, 'card', card_ref, 'name', name, 'host', host, 'made_by', made_by, 'approved_by', approved_by,
           'from', extract(epoch FROM valid_from), 'to', extract(epoch FROM valid_to), 'ended', extract(epoch FROM ended_at), 'returned', returned)), '[]')
    FROM (SELECT * FROM visit WHERE valid_from IS NOT NULL AND sent_rev < rev ORDER BY made_at LIMIT 5) v;
$$;
-- After central has answered: the same list back. Names are kept here no longer than the visit
CREATE FUNCTION visits_sent(p jsonb) RETURNS void LANGUAGE sql AS $$
  UPDATE visit v SET sent_rev = (x->>'rev')::smallint, name = CASE WHEN ended_at IS NULL OR rev > (x->>'rev')::smallint THEN name END,
         host = CASE WHEN ended_at IS NULL OR rev > (x->>'rev')::smallint THEN host END
    FROM jsonb_array_elements(p) x WHERE v.visit_ref = (x->>'ref')::uuid;
$$;

------------------------------------------------------------- The door decision
-- Every other card goes to check_card() as it was. A visitor card is never in local_card, since central's lists must stay as central sent them.
ALTER FUNCTION check_card(uuid, uuid, smallint[]) RENAME TO check_ordinary_card;
CREATE FUNCTION check_card(p_door uuid, p_card uuid, p_extra smallint[] DEFAULT '{}') RETURNS text LANGUAGE plpgsql AS $$
DECLARE res text; v visit; d visitor_door; t timestamptz := clock_timestamp();
BEGIN
  IF p_card IS NULL OR NOT EXISTS (SELECT 1 FROM visitor_card WHERE card_ref = p_card) THEN RETURN check_ordinary_card(p_door, p_card, p_extra); END IF;
  SELECT * INTO v FROM visit WHERE card_ref = p_card AND ended_at IS NULL;
  SELECT * INTO d FROM visitor_door WHERE door_ref = p_door;
  IF NOT clock_ok() THEN res := 'clock_wrong';
  ELSIF v.valid_from IS NULL THEN res := 'card_not_valid';
  ELSIF t < v.valid_from OR t >= v.valid_to THEN res := 'card_expired';
  ELSIF d.door_ref IS NULL THEN res := 'no_right';
  ELSIF (SELECT t - synced_at <= d.max_offline FROM site_config) IS NOT TRUE THEN res := 'data_too_old';       -- the door's limit counts for visitors too
  ELSE res := 'allow'; END IF;
  PERFORM add_event(p_door, p_card, v.visit_ref, res);
  RETURN res;
END $$;

------------------------------------------------------------- From the package
ALTER FUNCTION apply_package(jsonb) RENAME TO apply_staff;
CREATE FUNCTION apply_package(p jsonb) RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE v bigint := apply_staff(p); a jsonb := p->'site_admin'->'visitors';
BEGIN
  IF jsonb_typeof(a) IS DISTINCT FROM 'object' THEN RETURN v; END IF;
  DELETE FROM visitor_card;
  INSERT INTO visitor_card SELECT (x->>'ref')::uuid, x->>'card_no', x->>'qr_ref' FROM jsonb_array_elements(a->'cards') x;
  DELETE FROM visitor_door;
  INSERT INTO visitor_door SELECT (x->>'ref')::uuid, make_interval(secs => (x->>'offline')::float8) FROM jsonb_array_elements(a->'doors') x;
  INSERT INTO visitor_rule (issuers, second) VALUES ((a->>'issuers')::boolean, (a->>'second')::boolean)
  ON CONFLICT (one) DO UPDATE SET issuers = EXCLUDED.issuers, second = EXCLUDED.second;
  RETURN v;
END $$;

REVOKE ALL ON FUNCTION need_visit_staff(uuid), need_text(text, text), register_visit(uuid, uuid, text, text, boolean), approve_visit(uuid, uuid), end_visit(uuid, uuid, boolean),
  visits_to_send(), visits_sent(jsonb), check_card(uuid, uuid, smallint[]), apply_package(jsonb) FROM PUBLIC;
GRANT SELECT ON visitor_card, visitor_door, visitor_rule, visit TO site_web;
GRANT EXECUTE ON FUNCTION register_visit(uuid, uuid, text, text, boolean), approve_visit(uuid, uuid), end_visit(uuid, uuid, boolean) TO site_web;
COMMIT;
