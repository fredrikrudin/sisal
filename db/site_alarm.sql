-- Documentation: site_alarm.md
-- CENTRAL database: the alarm by e-mail when a site is lost: an option, who gets it, and what waits to be sent (PostgreSQL 15+)
-- Run after site_staff.sql, as the owner of the tables.
--
-- The same rules for the demo are in web/sisal_web/site_alarm.py.
BEGIN;

---------------------------------------------------------------- The setting
-- One list for every site (location_id empty), and one more for each site that wants it. No row, or enabled = false: no mail.
CREATE TABLE site_alarm (
  id             int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  location_id    bigint     REFERENCES location(id),
  enabled        boolean    NOT NULL DEFAULT false,
  recipients_enc bytea,                              -- the addresses, as a JSON list. Place: site_alarm.recipients_enc:<public_ref>
  key_id         smallint,
  lost_after     varchar(7) NOT NULL DEFAULT 'offline' CHECK (lost_after IN ('offline','down')),   -- 15 minutes or 4 hours
  about_cards    boolean    NOT NULL DEFAULT true,   -- stopped cards that can still open doors
  about_back     boolean    NOT NULL DEFAULT true,   -- the site is back, for a list that was told that it was lost
  CHECK ((recipients_enc IS NULL) = (key_id IS NULL)),
  CHECK (NOT enabled OR recipients_enc IS NOT NULL)
);
CREATE UNIQUE INDEX ux_site_alarm ON site_alarm (COALESCE(location_id, 0));

ALTER TABLE site_alarm
  ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  ADD created_at timestamptz NOT NULL,
  ADD created_by bigint NOT NULL REFERENCES actor(id),
  ADD updated_at timestamptz,
  ADD updated_by bigint REFERENCES actor(id),
  ADD row_version int NOT NULL;
CREATE TRIGGER trg_stamp BEFORE INSERT OR UPDATE ON site_alarm FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_history AFTER INSERT OR UPDATE ON site_alarm FOR EACH ROW EXECUTE FUNCTION log_change();

------------------------------------------------------------ What waits to be sent
-- One row per list and thing that happened. No name, card number or address.
CREATE TABLE site_alarm_mail (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  alarm_id   int         NOT NULL REFERENCES site_alarm(id),
  site_id    bigint      NOT NULL REFERENCES site_node(id),
  kind       varchar(5)  NOT NULL CHECK (kind IN ('lost','back','cards')),
  state      varchar(12),                            -- for lost: offline, down, failing or away
  cards      int,                                    -- for cards: how many
  open_until timestamptz,                            -- for cards: when the last one stops by itself
  seen_at    timestamptz,                            -- the last contact
  at         timestamptz NOT NULL DEFAULT now(),
  tries      int         NOT NULL DEFAULT 0,
  next_try   timestamptz NOT NULL DEFAULT now(),
  done_at    timestamptz,                            -- sent, given up, or the list was turned off
  CHECK ((kind = 'lost') = (state IS NOT NULL)),
  CHECK ((kind = 'cards') = (cards IS NOT NULL AND open_until IS NOT NULL))
);
CREATE INDEX ix_site_alarm_mail ON site_alarm_mail (alarm_id, site_id, id);
CREATE INDEX ix_site_alarm_wait ON site_alarm_mail (next_try) WHERE done_at IS NULL;

-- Called by watch_sites() and by the trigger below. p_alarm: only this list.
CREATE FUNCTION queue_site_alarm(p_site bigint, p_kind text, p_state text DEFAULT NULL, p_cards int DEFAULT NULL, p_until timestamptz DEFAULT NULL,
  p_alarm int DEFAULT NULL) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a site_alarm; last text; s site_node;
BEGIN
  SELECT * INTO s FROM site_node WHERE id = p_site;
  FOR a IN SELECT * FROM site_alarm x WHERE x.enabled AND (x.location_id IS NULL OR x.location_id = s.location_id) AND (p_alarm IS NULL OR x.id = p_alarm) ORDER BY x.id LOOP
    CONTINUE WHEN p_kind = 'lost' AND p_state = 'offline' AND a.lost_after = 'down';
    CONTINUE WHEN p_kind = 'cards' AND NOT a.about_cards;
    IF p_kind = 'back' THEN                          -- only for a list that was told. The row is kept also when no mail is wanted
      SELECT m.kind INTO last FROM site_alarm_mail m WHERE m.alarm_id = a.id AND m.site_id = p_site AND m.kind <> 'cards' ORDER BY m.id DESC LIMIT 1;
      CONTINUE WHEN last IS DISTINCT FROM 'lost';
    END IF;
    INSERT INTO site_alarm_mail (alarm_id, site_id, kind, state, cards, open_until, seen_at, done_at)
    VALUES (a.id, p_site, p_kind, p_state, p_cards, p_until, s.seen_at, CASE WHEN p_kind = 'back' AND NOT a.about_back THEN now() END);
  END LOOP;
END $$;

-- Turned on: a site that is lost already is news to the list. Turned off: nothing more is sent, and nobody has been told anything.
CREATE FUNCTION site_alarm_switched() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE was boolean := false;
BEGIN
  IF TG_OP = 'UPDATE' THEN was := OLD.enabled; END IF;
  IF NEW.enabled AND NOT was THEN
    PERFORM queue_site_alarm(s.id, 'lost', s.announced, p_alarm => NEW.id) FROM site_node s
      WHERE s.announced <> 'online' AND s.status <> 'retired' AND (NEW.location_id IS NULL OR s.location_id = NEW.location_id);
  ELSIF was AND NOT NEW.enabled THEN
    DELETE FROM site_alarm_mail WHERE alarm_id = NEW.id;
  END IF;
  PERFORM log_security_event('admin', 'e-mail alarm about sites changed', 'ok', COALESCE('person ' || me(), 'system'),
    p_detail => CASE WHEN NEW.enabled THEN 'on, after ' || NEW.lost_after ELSE 'off' END, p_place => NEW.location_id);
  RETURN NULL;
END $$;
CREATE TRIGGER trg_switched AFTER INSERT OR UPDATE ON site_alarm FOR EACH ROW EXECUTE FUNCTION site_alarm_switched();

-- A list is moved to another site by making a new one
CREATE FUNCTION protect_site_alarm() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.location_id IS DISTINCT FROM OLD.location_id THEN RAISE EXCEPTION 'Add a new row for another site'; END IF;
  IF NEW.location_id IS NOT NULL AND site_of(NEW.location_id) IS DISTINCT FROM NEW.location_id THEN RAISE EXCEPTION 'Not a site'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_protect BEFORE INSERT OR UPDATE ON site_alarm FOR EACH ROW EXECUTE FUNCTION protect_site_alarm();

------------------------------------------------------------------- Sending
-- The list whose turn it is, with everything that waits for it, so that it becomes one mail. No row: nothing to send. It counts as a try
-- at once, so a mail that makes the sender crash is not tried for ever, and two senders never take the same one.
CREATE FUNCTION next_site_alarm() RETURNS TABLE (alarm_id int, alarm_ref uuid, location_id bigint, recipients_enc bytea, key_id smallint, mails jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a site_alarm;
BEGIN
  SELECT x.* INTO a FROM site_alarm x WHERE x.enabled AND EXISTS (SELECT 1 FROM site_alarm_mail m WHERE m.alarm_id = x.id AND m.done_at IS NULL AND m.next_try <= now())
   ORDER BY x.id LIMIT 1 FOR UPDATE SKIP LOCKED;
  IF NOT FOUND THEN RETURN; END IF;
  UPDATE site_alarm_mail m SET tries = m.tries + 1, next_try = now() + (ARRAY['1 minute','5 minutes','15 minutes','1 hour'])[LEAST(m.tries + 1, 4)]::interval
   WHERE m.alarm_id = a.id AND m.done_at IS NULL;
  -- old rows are not needed, except the latest about each site: it says whether the list has been told
  DELETE FROM site_alarm_mail m WHERE m.alarm_id = a.id AND m.done_at < now() - interval '30 days'
     AND EXISTS (SELECT 1 FROM site_alarm_mail n WHERE n.alarm_id = m.alarm_id AND n.site_id = m.site_id AND n.kind <> 'cards' AND n.id > m.id);
  RETURN QUERY SELECT a.id, a.public_ref, a.location_id, a.recipients_enc, a.key_id,
    (SELECT jsonb_agg(jsonb_build_object('id', m.id, 'site', l.name, 'location_id', l.id, 'kind', m.kind, 'state', m.state, 'cards', m.cards, 'until', m.open_until, 'last_seen', m.seen_at, 'at', m.at) ORDER BY m.id)
       FROM site_alarm_mail m JOIN site_node s ON s.id = m.site_id JOIN location l ON l.id = s.location_id WHERE m.alarm_id = a.id AND m.done_at IS NULL);
END $$;

ALTER TABLE mail_log DROP CONSTRAINT mail_log_kind_check,
  ADD CONSTRAINT mail_log_kind_check CHECK (kind IN ('ticket','notice','cancelled','test','consent','reply','invitation','invitation_cancelled','site_alarm'));

-- After every attempt. p_ids: the ids in mails. 'failed' is tried again, five times in all. Anything else ends it.
CREATE FUNCTION site_alarm_sent(p_alarm int, p_ids bigint[], p_status text, p_error text DEFAULT NULL, p_own_server boolean DEFAULT false) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE a site_alarm; n int;
BEGIN
  SELECT * INTO a FROM site_alarm WHERE id = p_alarm;
  IF NOT FOUND THEN RAISE EXCEPTION 'No such list'; END IF;
  INSERT INTO mail_log (kind, location_id, own_server, status, error) VALUES ('site_alarm', a.location_id, p_own_server, p_status, p_error);
  UPDATE site_alarm_mail SET done_at = now() WHERE alarm_id = p_alarm AND id = ANY (p_ids) AND done_at IS NULL AND (p_status <> 'failed' OR tries >= 5);
  GET DIAGNOSTICS n = ROW_COUNT;
  IF p_status = 'failed' AND n > 0 THEN
    PERFORM log_security_event('system', 'an alarm could not be sent by e-mail', 'failed', 'system', p_detail => n || ' messages', p_place => a.location_id);
  END IF;
END $$;

------------------------------------------------------------------ The watch
-- As in site_offline.sql, and each thing is also put in the queue for the lists that want it
CREATE OR REPLACE FUNCTION watch_sites(p_from timestamptz DEFAULT NULL) RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s site_node; st text; o record; n int := 0; c int; open_to timestamptz;
BEGIN
  FOR s IN SELECT * FROM site_node WHERE synced_at IS NOT NULL AND status <> 'retired' ORDER BY id FOR UPDATE LOOP
    st := site_contact_state(s.id, p_from);
    IF st IN ('offline','down','failing','away') AND st <> s.announced AND (s.planned_until > now()) IS NOT TRUE THEN
      PERFORM log_security_event('system', 'a site is ' || st, 'failed', 'system',
        p_detail => format('%s, last contact %s UTC', s.code, to_char(s.seen_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI')), p_place => s.location_id);
      UPDATE site_node SET announced = st WHERE id = s.id;  n := n + 1;
      PERFORM queue_site_alarm(s.id, 'lost', st);
    ELSIF st = 'online' AND s.announced <> 'online' THEN
      PERFORM log_security_event('system', 'a site is back', 'ok', 'system', p_detail => COALESCE(s.code, ''), p_place => s.location_id);
      UPDATE site_node SET announced = 'online' WHERE id = s.id;  n := n + 1;
      PERFORM queue_site_alarm(s.id, 'back');
    END IF;
    IF site_contact_state(s.id) NOT IN ('online','catching up') THEN
      c := 0;  open_to := NULL;
      FOR o IN SELECT c.*, i.id AS card FROM site_open_cards(s.id) c LEFT JOIN credential k ON k.public_ref = c.card_ref LEFT JOIN issued_card i ON i.credential_id = k.id
                WHERE NOT EXISTS (SELECT 1 FROM site_card_warning w WHERE w.site_id = s.id AND w.card_ref = c.card_ref AND w.warned_at IS NOT NULL) LOOP
        INSERT INTO site_card_warning AS w (site_id, card_ref, warned_at) VALUES (s.id, o.card_ref, now())
        ON CONFLICT (site_id, card_ref) DO UPDATE SET warned_at = now();
        PERFORM log_security_event('system', 'a stopped card can still open doors', 'failed', 'system', p_detail => format('%s has no contact. Card %s, %s doors, until %s UTC at the latest',
          s.code, COALESCE(o.card::text, 'deleted'), cardinality(o.doors), to_char(o.open_until AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI')), p_place => s.location_id);
        n := n + 1;  c := c + 1;  open_to := GREATEST(open_to, o.open_until);
      END LOOP;
      IF c > 0 THEN PERFORM queue_site_alarm(s.id, 'cards', NULL, c, open_to); END IF;
    END IF;
  END LOOP;
  RETURN n;
END $$;

------------------------------------------------------------------ Row rules
ALTER TABLE site_alarm      ENABLE ROW LEVEL SECURITY;
ALTER TABLE site_alarm_mail ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_all ON site_alarm FOR ALL TO app_admin USING (may_mail('update', location_id));
REVOKE ALL ON site_alarm, site_alarm_mail FROM PUBLIC;
GRANT SELECT ON site_alarm TO app_admin;
GRANT INSERT (location_id, enabled, recipients_enc, key_id, lost_after, about_cards, about_back, public_ref),
      UPDATE (enabled, recipients_enc, key_id, lost_after, about_cards, about_back) ON site_alarm TO app_admin;

REVOKE ALL ON FUNCTION queue_site_alarm(bigint, text, text, int, timestamptz, int), next_site_alarm(), site_alarm_sent(int, bigint[], text, text, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION smtp_for(bigint), next_site_alarm(), site_alarm_sent(int, bigint[], text, text, boolean) TO app_sync;
COMMIT;
