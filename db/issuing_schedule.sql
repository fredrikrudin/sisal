-- Documentation: issuing_schedule.md
-- CENTRAL database: a timetable for a day or a week when many people get their card, and invitations (PostgreSQL 15+)
-- Run after sites.sql, as the owner of the tables. Set app.actor_id first: the settings row is stamped.
--
-- An admin sets the days, the opening hours and the breaks. The staff at the desk, issuers and admins, place each person in a
-- time of 5, 10 or 15 minutes. An option: a card can always be issued without a time.
-- The same rules for the demo are in web/sisal_web/schedule.py.
BEGIN;

------------------------------------------------------------------- The setting
CREATE TABLE issuing_policy (                         -- exactly one row
  id               boolean PRIMARY KEY DEFAULT true CHECK (id),
  issuing_schedule boolean NOT NULL DEFAULT true,     -- the default for every site
  week_start       varchar(8) NOT NULL DEFAULT 'monday' CHECK (week_start IN ('monday','saturday','sunday'))   -- the same for every site
);
ALTER TABLE site_policy ADD issuing_schedule boolean; -- a site's own choice; its admins can only turn it off

-- As in sites.sql, plus the setting above
CREATE OR REPLACE FUNCTION site_rules(p_site bigint, p_own boolean DEFAULT true) RETURNS site_policy LANGUAGE plpgsql STABLE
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
  r.issuing_schedule := COALESCE(o.issuing_schedule, (SELECT issuing_schedule FROM issuing_policy)) AND COALESCE(s.issuing_schedule, true);
  r.max_days         := LEAST(COALESCE(o.max_days, g.max_days), s.max_days);
  r.issuer_zones     := CASE WHEN s.issuer_zones IS NULL THEN o.issuer_zones WHEN o.issuer_zones IS NULL THEN s.issuer_zones
                             ELSE ARRAY(SELECT unnest(o.issuer_zones) INTERSECT SELECT unnest(s.issuer_zones)) END;
  RETURN r;
END $$;

CREATE OR REPLACE FUNCTION save_site_policy(p_site bigint, p_values jsonb, p_set_by text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r site_policy; n site_policy;
BEGIN
  INSERT INTO site_policy (location_id, set_by) VALUES (p_site, p_set_by) ON CONFLICT DO NOTHING;
  FOR r IN SELECT * FROM site_policy WHERE location_id = p_site AND (p_set_by = 'org' OR set_by = 'site') FOR UPDATE LOOP
    n := jsonb_populate_record(r, CASE WHEN r.set_by <> p_set_by
           THEN (SELECT COALESCE(jsonb_object_agg(x, NULL), '{}') FROM jsonb_object_keys(p_values) x) ELSE p_values END);
    UPDATE site_policy SET card_order = n.card_order, limited_access = n.limited_access, guest = n.guest, issuer_guests = n.issuer_guests,
           host_preregister = n.host_preregister, guest_scan = n.guest_scan, issuing_schedule = n.issuing_schedule, max_days = n.max_days, issuer_zones = n.issuer_zones
     WHERE location_id = p_site AND set_by = r.set_by;
  END LOOP;
END $$;

CREATE OR REPLACE FUNCTION set_site_policy(p_site bigint, p_values jsonb) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE org boolean := may_everywhere('admin', 'update'); f site_policy; n site_policy; k text; v boolean;
BEGIN
  IF p_site IS NULL OR site_of(p_site) IS DISTINCT FROM p_site THEN RAISE EXCEPTION 'No such site'; END IF;
  IF NOT may_at('admin', 'update', p_site) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  FOR k IN SELECT jsonb_object_keys(p_values) LOOP
    IF k NOT IN ('card_order','limited_access','guest','issuer_guests','host_preregister','guest_scan','issuing_schedule','max_days','issuer_zones') THEN
      RAISE EXCEPTION '% is the same for every site', k; END IF;
  END LOOP;
  n := jsonb_populate_record(NULL::site_policy, p_values);
  IF EXISTS (SELECT 1 FROM unnest(n.issuer_zones) x WHERE x IS NULL OR NOT EXISTS
               (SELECT 1 FROM zone z WHERE z.id = x AND z.location_id IS NULL AND z.min_factors = 1 AND NOT z.explicit_only)) THEN
    RAISE EXCEPTION 'Issuers cannot be allowed to give that zone'; END IF;
  f := site_rules(p_site, false);
  IF NOT org AND ((f.card_order AND NOT n.card_order) OR (f.limited_access AND NOT n.limited_access) OR (f.guest AND NOT n.guest)
      OR (n.issuer_guests AND NOT f.issuer_guests) OR (n.host_preregister AND NOT f.host_preregister) OR (n.guest_scan AND NOT f.guest_scan)
      OR (n.issuing_schedule AND NOT f.issuing_schedule)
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

------------------------------------------------------------------ The timetable
-- Every time is a multiple of five minutes
CREATE FUNCTION on_five(p time) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT extract(epoch FROM p)::int % 300 = 0 $$;

CREATE TABLE issuing_schedule (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  location_id  bigint       NOT NULL REFERENCES location(id),     -- the site
  name         varchar(60)  NOT NULL CHECK (length(trim(name)) >= 2),
  place        varchar(100) NOT NULL,                  -- where to come; in the invitation
  days         date[]       NOT NULL CHECK (cardinality(days) BETWEEN 1 AND 31 AND array_position(days, NULL) IS NULL),
  opens        time(0)      NOT NULL,                  -- local time, the same every day
  closes       time(0)      NOT NULL,
  slot_minutes smallint     NOT NULL CHECK (slot_minutes IN (5,10,15)),    -- the usual length; the desk can choose another
  CHECK (opens < closes AND on_five(opens) AND on_five(closes))
);
CREATE INDEX ix_issuing_schedule_site ON issuing_schedule (location_id);

-- Week 1 is the first with at least four days in the new year, so the fourth day of a week decides which year it belongs to.
-- From Monday this is the Swedish number, the same as extract(week FROM day).
CREATE FUNCTION week_number(p_day date) RETURNS int LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT (extract(doy FROM p_day + 3 - (extract(dow FROM p_day)::int - CASE week_start WHEN 'monday' THEN 1 WHEN 'saturday' THEN 6 ELSE 0 END + 7) % 7)::int - 1) / 7 + 1
    FROM issuing_policy;
$$;

CREATE TABLE issuing_break (
  schedule_id bigint     NOT NULL REFERENCES issuing_schedule(id) ON DELETE CASCADE,
  kind        varchar(5) NOT NULL CHECK (kind IN ('break','lunch')),
  starts      time(0)    NOT NULL,
  ends        time(0)    NOT NULL,
  PRIMARY KEY (schedule_id, starts),
  CHECK (starts < ends AND on_five(starts) AND on_five(ends))
);

CREATE TABLE issuing_booking (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  schedule_id bigint      NOT NULL REFERENCES issuing_schedule(id),
  person_id   bigint      NOT NULL REFERENCES person(id),
  day         date        NOT NULL,
  starts      time(0)     NOT NULL CHECK (on_five(starts)),
  minutes     smallint    NOT NULL CHECK (minutes IN (5,10,15)),
  booked_by   bigint      NOT NULL REFERENCES person(id),
  email_enc   bytea,                                   -- for the invitation. Never in the history, like every _enc
  key_id      smallint,
  done_at     timestamptz,                             -- got the card, or ticked off by the desk
  invite      varchar(10) CHECK (invite IN ('sending','sent','failed','not_set_up')),
  invited_day date,                                    -- what the last invitation that was sent said, to see when it is out of date
  invited_starts time(0),
  invited_minutes smallint,
  invited_place varchar(100),
  sends       smallint    NOT NULL DEFAULT 0 CHECK (sends BETWEEN 0 AND 5),
  CHECK ((email_enc IS NULL) = (key_id IS NULL)),
  CHECK (num_nulls(invited_day, invited_starts, invited_minutes, invited_place) IN (0, 4))
);
CREATE INDEX ix_issuing_booking        ON issuing_booking (schedule_id, day, starts);
CREATE INDEX ix_issuing_booking_person ON issuing_booking (person_id) WHERE done_at IS NULL;

CREATE FUNCTION booking_at(p_day date, p_starts time, p_minutes int DEFAULT 0) RETURNS timestamptz LANGUAGE sql STABLE
SET search_path = public, pg_temp AS $$
  SELECT (p_day + p_starts + make_interval(mins => p_minutes)) AT TIME ZONE 'Europe/Stockholm';
$$;

-- Is the desk open the whole time, with no break in it? Dates with times, so that nothing wraps around at midnight
CREATE FUNCTION fits_schedule(p_schedule bigint, p_day date, p_starts time, p_minutes int) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM issuing_schedule s WHERE s.id = p_schedule AND p_day = ANY (s.days)
                    AND s.opens <= p_starts AND p_day + p_starts + make_interval(mins => p_minutes) <= p_day + s.closes)
     AND NOT EXISTS (SELECT 1 FROM issuing_break b WHERE b.schedule_id = p_schedule
                    AND p_starts < b.ends AND p_day + b.starts < p_day + p_starts + make_interval(mins => p_minutes));
$$;

-- Checked for every write, whichever function makes it. Two at once wait for each other at the schedule's row.
CREATE FUNCTION check_booking() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND (NEW.schedule_id, NEW.person_id, NEW.booked_by) IS DISTINCT FROM (OLD.schedule_id, OLD.person_id, OLD.booked_by) THEN
    RAISE EXCEPTION 'A booking keeps its person and its schedule'; END IF;
  IF TG_OP = 'UPDATE' AND (NEW.day, NEW.starts, NEW.minutes) = (OLD.day, OLD.starts, OLD.minutes) THEN RETURN NEW; END IF;
  PERFORM 1 FROM issuing_schedule WHERE id = NEW.schedule_id FOR UPDATE;
  IF NOT fits_schedule(NEW.schedule_id, NEW.day, NEW.starts, NEW.minutes) THEN RAISE EXCEPTION 'The desk is not open all that time'; END IF;
  IF booking_at(NEW.day, NEW.starts, NEW.minutes) <= now() THEN RAISE EXCEPTION 'That time has passed'; END IF;
  IF EXISTS (SELECT 1 FROM issuing_booking b WHERE b.schedule_id = NEW.schedule_id AND b.day = NEW.day AND b.id <> NEW.id
              AND (b.day + b.starts, b.day + b.starts + make_interval(mins => b.minutes))
         OVERLAPS (NEW.day + NEW.starts, NEW.day + NEW.starts + make_interval(mins => NEW.minutes))) THEN
    RAISE EXCEPTION 'That time is taken'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON issuing_booking FOR EACH ROW EXECUTE FUNCTION check_booking();

----------------------------------------------------------------- Who may do what
-- Setting the hours takes 'access' 'update', which an issuer does not have. The desk needs the right to handle cards.
CREATE FUNCTION may_schedule(p_action text, p_site bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((site_rules(p_site)).issuing_schedule, false)
     AND CASE p_action WHEN 'plan' THEN may_at('access', 'update', p_site) WHEN 'desk' THEN may_at('card', 'update', p_site) ELSE false END;
$$;

-- Make a schedule (p_id empty) or change one. p_breaks: [{"kind": "lunch", "starts": "12:00", "ends": "13:00"}]
CREATE FUNCTION save_issuing_schedule(p_id bigint, p_site bigint, p_name text, p_place text, p_days date[], p_opens time, p_closes time,
  p_slot_minutes int, p_breaks jsonb DEFAULT '[]') RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint := p_id; o issuing_schedule; d date[]; today date := (now() AT TIME ZONE 'Europe/Stockholm')::date; lost int;
BEGIN
  IF p_id IS NOT NULL THEN
    SELECT * INTO o FROM issuing_schedule WHERE id = p_id FOR UPDATE;
    IF o.id IS NULL OR NOT may_schedule('desk', o.location_id) THEN RAISE EXCEPTION 'No such schedule'; END IF;
    p_site := o.location_id;
  ELSIF p_site IS NULL OR site_of(p_site) IS DISTINCT FROM p_site THEN RAISE EXCEPTION 'No such site'; END IF;
  IF NOT may_schedule('plan', p_site) THEN RAISE EXCEPTION 'Only an admin of the site can set the schedule, and only when it is turned on'; END IF;
  d := ARRAY(SELECT DISTINCT x FROM unnest(p_days) x ORDER BY x);
  IF EXISTS (SELECT 1 FROM unnest(d) x WHERE x NOT BETWEEN today AND today + 366 AND NOT x = ANY (COALESCE(o.days, '{}'))) THEN
    RAISE EXCEPTION 'Choose days from today and at most a year ahead'; END IF;
  IF jsonb_array_length(p_breaks) > 6 THEN RAISE EXCEPTION 'At most 6 breaks a day'; END IF;
  IF p_id IS NULL THEN
    INSERT INTO issuing_schedule (location_id, name, place, days, opens, closes, slot_minutes)
    VALUES (p_site, p_name, p_place, d, p_opens, p_closes, p_slot_minutes) RETURNING id INTO i;
  ELSE
    UPDATE issuing_schedule SET name = p_name, place = p_place, days = d, opens = p_opens, closes = p_closes, slot_minutes = p_slot_minutes WHERE id = i;
    DELETE FROM issuing_break WHERE schedule_id = i;
  END IF;
  INSERT INTO issuing_break (schedule_id, kind, starts, ends)
  SELECT i, b.kind, b.starts, b.ends FROM jsonb_to_recordset(p_breaks) AS b(kind text, starts time, ends time);
  IF EXISTS (SELECT 1 FROM issuing_break b WHERE b.schedule_id = i AND (b.starts < p_opens OR b.ends > p_closes
              OR EXISTS (SELECT 1 FROM issuing_break x WHERE x.schedule_id = i AND x.starts < b.starts AND x.ends > b.starts))) THEN
    RAISE EXCEPTION 'Breaks must be within the opening hours and not overlap'; END IF;
  IF NOT EXISTS (SELECT 1 FROM generate_series(d[1] + p_opens, d[1] + p_closes, interval '5 minutes') t
                  WHERE t::date = d[1] AND fits_schedule(i, d[1], t::time, p_slot_minutes)) THEN
    RAISE EXCEPTION 'There is no room for anyone between the breaks'; END IF;
  SELECT count(*) INTO lost FROM issuing_booking WHERE schedule_id = i AND NOT fits_schedule(i, day, starts, minutes);
  IF lost > 0 THEN RAISE EXCEPTION '% booked times do not fit the new hours. Move or remove them first', lost; END IF;
  RETURN i;
END $$;

-- Tell those with an invitation first (booking_told): their addresses are deleted here
CREATE FUNCTION delete_issuing_schedule(p_id bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s bigint;
BEGIN
  SELECT location_id INTO s FROM issuing_schedule WHERE id = p_id FOR UPDATE;
  IF s IS NULL OR NOT may_schedule('plan', s) THEN RAISE EXCEPTION 'No such schedule, or not yours to delete'; END IF;
  DELETE FROM issuing_booking WHERE schedule_id = p_id;
  DELETE FROM issuing_schedule WHERE id = p_id;
END $$;

------------------------------------------------------- People, placed by the desk
-- p_ref is the booking's public_ref: the application needs it first, since it is part of the encryption
CREATE FUNCTION book_card_time(p_ref uuid, p_schedule bigint, p_person bigint, p_day date, p_starts time, p_minutes int DEFAULT NULL,
  p_email_enc bytea DEFAULT NULL, p_key_id smallint DEFAULT NULL) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s issuing_schedule; i bigint;
BEGIN
  SELECT * INTO s FROM issuing_schedule WHERE id = p_schedule;
  IF s.id IS NULL OR NOT may_schedule('desk', s.location_id) THEN RAISE EXCEPTION 'No such schedule'; END IF;
  IF NOT may_person('card', 'update', p_person) THEN RAISE EXCEPTION 'No such person'; END IF;
  IF home_site(p_person) IS DISTINCT FROM s.location_id THEN RAISE EXCEPTION 'The person''s own site handles their card'; END IF;
  IF is_guest(p_person) THEN RAISE EXCEPTION 'A guest gets the card when they arrive'; END IF;
  IF EXISTS (SELECT 1 FROM person_block WHERE person_id = p_person AND lifted_at IS NULL) THEN RAISE EXCEPTION 'The person is blocked'; END IF;
  PERFORM 1 FROM person WHERE id = p_person FOR UPDATE;          -- so that two desks cannot give the same person two times
  IF EXISTS (SELECT 1 FROM issuing_booking WHERE person_id = p_person AND done_at IS NULL AND booking_at(day, starts, minutes) > now()) THEN
    RAISE EXCEPTION 'The person already has a time'; END IF;
  INSERT INTO issuing_booking (public_ref, schedule_id, person_id, day, starts, minutes, booked_by, email_enc, key_id)
  VALUES (p_ref, p_schedule, p_person, p_day, p_starts, COALESCE(p_minutes, s.slot_minutes), me(), p_email_enc, p_key_id) RETURNING id INTO i;
  RETURN i;
END $$;

-- For the functions below: the booking, when I work at the desk there
CREATE FUNCTION desk_booking(p_booking bigint) RETURNS issuing_booking LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE b issuing_booking;
BEGIN
  SELECT * INTO b FROM issuing_booking WHERE id = p_booking FOR UPDATE;
  IF b.id IS NULL OR NOT may_schedule('desk', (SELECT location_id FROM issuing_schedule WHERE id = b.schedule_id)) THEN
    RAISE EXCEPTION 'No such booking'; END IF;
  RETURN b;
END $$;

-- p_new_email: false keeps the address and ignores the last two. A new address has no invitation yet, so tell the old one first
CREATE FUNCTION change_card_time(p_booking bigint, p_day date, p_starts time, p_minutes int, p_new_email boolean DEFAULT false,
  p_email_enc bytea DEFAULT NULL, p_key_id smallint DEFAULT NULL) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE b issuing_booking := desk_booking(p_booking);
BEGIN
  IF b.done_at IS NOT NULL THEN RAISE EXCEPTION 'The person has already been here'; END IF;
  UPDATE issuing_booking SET day = p_day, starts = p_starts, minutes = p_minutes WHERE id = b.id;
  IF p_new_email THEN
    UPDATE issuing_booking SET email_enc = p_email_enc, key_id = p_key_id, invite = NULL,
           invited_day = NULL, invited_starts = NULL, invited_minutes = NULL, invited_place = NULL WHERE id = b.id;
  END IF;
END $$;

CREATE FUNCTION remove_card_time(p_booking bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE b issuing_booking := desk_booking(p_booking);
BEGIN
  DELETE FROM issuing_booking WHERE id = b.id;
END $$;

CREATE FUNCTION tick_card_time(p_booking bigint, p_done boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE b issuing_booking := desk_booking(p_booking);
BEGIN
  IF p_done IS NULL THEN RAISE EXCEPTION 'Answer yes or no'; END IF;
  UPDATE issuing_booking SET done_at = CASE WHEN p_done THEN COALESCE(done_at, now()) END WHERE id = b.id;
END $$;

-- A card is handed over: the person's time is done, unless another card of theirs is still on its way
CREATE FUNCTION card_time_done() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  UPDATE issuing_booking SET done_at = now() WHERE person_id = NEW.person_id AND done_at IS NULL
     AND NOT EXISTS (SELECT 1 FROM issued_card WHERE person_id = NEW.person_id AND status IN ('ordered','approved','produced'));
  RETURN NULL;
END $$;
CREATE TRIGGER trg_card_time AFTER UPDATE OF status ON issued_card FOR EACH ROW
  WHEN (NEW.status = 'active' AND OLD.status <> 'active') EXECUTE FUNCTION card_time_done();

------------------------------------------------------------------ Invitations
ALTER TABLE mail_log ALTER kind TYPE varchar(20), DROP CONSTRAINT mail_log_kind_check,
  ADD CONSTRAINT mail_log_kind_check CHECK (kind IN ('ticket','notice','cancelled','test','consent','reply','invitation','invitation_cancelled'));

-- Before a mail is sent. Returns its number, which is the version of the calendar entry.
CREATE FUNCTION start_invitation(p_booking bigint) RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE b issuing_booking := desk_booking(p_booking);
BEGIN
  IF b.email_enc IS NULL THEN RAISE EXCEPTION 'Write an e-mail address first'; END IF;
  IF b.done_at IS NOT NULL OR booking_at(b.day, b.starts) <= now() THEN RAISE EXCEPTION 'The time has passed, or the person has already been here'; END IF;
  IF EXISTS (SELECT 1 FROM person_block WHERE person_id = b.person_id AND lifted_at IS NULL) THEN RAISE EXCEPTION 'The person is blocked'; END IF;
  -- after ten minutes the server that was sending it has stopped, and the desk may try again
  IF b.invite = 'sending' AND b.updated_at > now() - interval '10 minutes' THEN RAISE EXCEPTION 'The invitation is already on its way'; END IF;
  IF b.sends >= 5 THEN RAISE EXCEPTION 'This person has been sent 5 mails about the time. Call them instead'; END IF;
  UPDATE issuing_booking SET invite = 'sending', sends = sends + 1 WHERE id = b.id;
  RETURN b.sends + 1;
END $$;

-- After it. The last four are what the mail said; the booking may have been moved since.
CREATE FUNCTION log_invitation(p_booking bigint, p_status text, p_error text, p_day date, p_starts time, p_minutes int, p_place text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE b issuing_booking := desk_booking(p_booking); s bigint;
BEGIN
  IF b.invite IS DISTINCT FROM 'sending' THEN RAISE EXCEPTION 'No invitation is on its way'; END IF;
  SELECT location_id INTO s FROM issuing_schedule WHERE id = b.schedule_id;
  IF p_status = 'sent' THEN
    UPDATE issuing_booking SET invite = 'sent', invited_day = p_day, invited_starts = p_starts, invited_minutes = p_minutes, invited_place = p_place WHERE id = b.id;
  ELSE UPDATE issuing_booking SET invite = p_status WHERE id = b.id; END IF;
  INSERT INTO mail_log (kind, location_id, own_server, status, error)
  VALUES ('invitation', s, COALESCE((SELECT own FROM smtp_for(s)), false), p_status, p_error);
END $$;

-- The booking is gone by then, so the site is given. The address is never saved.
CREATE FUNCTION log_cancelled_invitation(p_site bigint, p_status text, p_error text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF NOT may_schedule('desk', p_site) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  INSERT INTO mail_log (kind, location_id, own_server, status, error)
  VALUES ('invitation_cancelled', p_site, COALESCE((SELECT own FROM smtp_for(p_site)), false), p_status, p_error);
END $$;

-- Has the person an invitation to a time that has not come yet, so that they must be told when it is removed?
CREATE FUNCTION booking_told(b issuing_booking) RETURNS boolean LANGUAGE sql STABLE SET search_path = public, pg_temp AS $$
  SELECT b.invited_day IS NOT NULL AND b.done_at IS NULL AND booking_at(b.invited_day, b.invited_starts) > now();
$$;

------------------------------------------------------------------ Deletion
-- Every hour or night: schedules whose last day is more than 30 days ago, with their bookings and addresses
CREATE FUNCTION delete_old_schedules() RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE old bigint[];
BEGIN
  old := ARRAY(SELECT id FROM issuing_schedule WHERE days[cardinality(days)] < (now() AT TIME ZONE 'Europe/Stockholm')::date - 30 FOR UPDATE);
  DELETE FROM issuing_booking  WHERE schedule_id = ANY (old);
  DELETE FROM issuing_schedule WHERE id = ANY (old);
  RETURN cardinality(old);
END $$;

-------------------------------- UUID, date, actor and history, as everywhere
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['issuing_policy','issuing_schedule','issuing_booking'] LOOP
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
INSERT INTO issuing_policy DEFAULT VALUES;

------------------------------------------------------------------ Row rules
ALTER TABLE issuing_policy   ENABLE ROW LEVEL SECURITY;
ALTER TABLE issuing_schedule ENABLE ROW LEVEL SECURITY;
ALTER TABLE issuing_break    ENABLE ROW LEVEL SECURITY;
ALTER TABLE issuing_booking  ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON issuing_policy   FOR SELECT TO app_user  USING (true);
CREATE POLICY p_edit ON issuing_policy   FOR UPDATE TO app_admin USING (may_everywhere('admin', 'update'));
CREATE POLICY p_read ON issuing_schedule FOR SELECT TO app_admin USING (may_schedule('desk', location_id));
CREATE POLICY p_read ON issuing_break    FOR SELECT TO app_admin USING (EXISTS (SELECT 1 FROM issuing_schedule s WHERE s.id = schedule_id));
CREATE POLICY p_read ON issuing_booking  FOR SELECT TO app_admin USING (EXISTS (SELECT 1 FROM issuing_schedule s WHERE s.id = schedule_id));

-- For the holder's own page: their coming time, and nothing about anybody else
CREATE FUNCTION my_card_time() RETURNS TABLE (day date, starts time, place varchar, site varchar) LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT b.day, b.starts, s.place, l.name FROM issuing_booking b JOIN issuing_schedule s ON s.id = b.schedule_id JOIN location l ON l.id = s.location_id
   WHERE b.person_id = me() AND b.done_at IS NULL AND booking_at(b.day, b.starts, b.minutes) > now() ORDER BY b.day, b.starts LIMIT 1;
$$;

REVOKE ALL ON issuing_policy, issuing_schedule, issuing_break, issuing_booking FROM PUBLIC;
GRANT SELECT ON issuing_policy TO app_user;
GRANT UPDATE (issuing_schedule, week_start) ON issuing_policy TO app_admin;
GRANT SELECT ON issuing_schedule, issuing_break, issuing_booking TO app_admin;       -- written only by the functions

REVOKE ALL ON FUNCTION week_number(date), fits_schedule(bigint,date,time,int), may_schedule(text,bigint),
  save_issuing_schedule(bigint,bigint,text,text,date[],time,time,int,jsonb), delete_issuing_schedule(bigint),
  book_card_time(uuid,bigint,bigint,date,time,int,bytea,smallint), desk_booking(bigint),
  change_card_time(bigint,date,time,int,boolean,bytea,smallint), remove_card_time(bigint), tick_card_time(bigint,boolean),
  start_invitation(bigint), log_invitation(bigint,text,text,date,time,int,text), log_cancelled_invitation(bigint,text,text),
  delete_old_schedules(), my_card_time() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION may_schedule(text,bigint), save_issuing_schedule(bigint,bigint,text,text,date[],time,time,int,jsonb),
  delete_issuing_schedule(bigint), book_card_time(uuid,bigint,bigint,date,time,int,bytea,smallint),
  change_card_time(bigint,date,time,int,boolean,bytea,smallint), remove_card_time(bigint), tick_card_time(bigint,boolean),
  start_invitation(bigint), log_invitation(bigint,text,text,date,time,int,text), log_cancelled_invitation(bigint,text,text) TO app_admin;
GRANT EXECUTE ON FUNCTION my_card_time(), week_number(date) TO app_user;
GRANT EXECUTE ON FUNCTION delete_old_schedules() TO app_sync;
COMMIT;
