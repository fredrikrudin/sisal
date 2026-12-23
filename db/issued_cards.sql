-- Documentation: issued_cards.md
-- CENTRAL database: photos, card designs and issued ID cards (PostgreSQL 15+)
-- Run after admin_accounts.sql, as the owner of the tables.
BEGIN;
INSERT INTO data_class VALUES ('photo','Photos of people'), ('card','Ordering and issuing ID cards');

--------------------------------------------------------------------- Photos
CREATE TABLE person_photo (
  id           bigint PRIMARY KEY,
  person_id    bigint      NOT NULL REFERENCES person(id),
  image_enc    bytea       NOT NULL CHECK (length(image_enc) BETWEEN 1 AND 2000000), -- encrypted by the application
  key_id       smallint    NOT NULL,
  mime_type    varchar(10) NOT NULL CHECK (mime_type IN ('image/jpeg','image/png')),
  taken_at     timestamptz NOT NULL,
  status       varchar(8)  NOT NULL DEFAULT 'new' CHECK (status IN ('new','approved','rejected')),
  approved_by  bigint      REFERENCES person(id),
  delete_after date        NOT NULL,               -- retention time (GDPR)
  CHECK ((status = 'approved') = (approved_by IS NOT NULL)),
  CHECK (approved_by <> person_id)
);
CREATE INDEX ix_photo_person ON person_photo (person_id);

--------------------------------------------------------------- Card designs
CREATE TABLE card_design (
  id                 int PRIMARY KEY,
  code               varchar(30)  NOT NULL,        -- 'employee', 'contractor'
  version            smallint     NOT NULL,        -- a changed design is a new version
  credential_type_id smallint     NOT NULL REFERENCES credential_type(id),
  layout             jsonb        NOT NULL,        -- positions, colours and which fields to print
  kind               varchar(6)   NOT NULL DEFAULT 'id' CHECK (kind IN ('id','permit')),  -- permit = driver permit
  max_months         smallint     NOT NULL DEFAULT 24 CHECK (max_months BETWEEN 1 AND 60),
  active             boolean      NOT NULL DEFAULT true,
  UNIQUE (code, version)
);

-------------------------------------------------------------- Issued cards
CREATE TABLE issued_card (
  id               bigint PRIMARY KEY,
  card_no          varchar(20) NOT NULL UNIQUE,    -- printed on the card; not a secret
  person_id        bigint      NOT NULL REFERENCES person(id),
  credential_id    bigint      NOT NULL UNIQUE REFERENCES credential(id),
  design_id        int         NOT NULL REFERENCES card_design(id),
  kind             varchar(6)  NOT NULL CHECK (kind IN ('id','permit')),  -- copied from the design; a permit opens no doors
  photo_id         bigint      NOT NULL REFERENCES person_photo(id),
  printed_enc      bytea       NOT NULL,           -- encrypted: exactly the text printed on the card
  key_id           smallint    NOT NULL,
  chip_bidx        bytea       UNIQUE,             -- HMAC of the chip's serial number
  chip_key_version smallint,                       -- which HSM master key; never the key itself
  valid_from       timestamptz NOT NULL,
  valid_to         timestamptz NOT NULL,           -- what the system uses
  printed_valid_to date        NOT NULL,           -- what the card says
  status           varchar(8)  NOT NULL DEFAULT 'ordered'
                   CHECK (status IN ('ordered','approved','produced','active','ended')),
  ordered_by       bigint      NOT NULL REFERENCES person(id),
  approved_by      bigint      REFERENCES person(id),
  produced_by      bigint      REFERENCES person(id),
  handed_over_by   bigint      REFERENCES person(id),
  handed_over_at   timestamptz,
  id_check         varchar(15) CHECK (id_check IN ('passport','national_id','driving_licence')),
  ended_at         timestamptz,
  end_reason       varchar(10) CHECK (end_reason IN
                   ('cancelled','returned','lost','stolen','damaged','replaced','left','expired')),
  destroyed_at     timestamptz,
  CHECK (valid_to > valid_from),
  CONSTRAINT card_two_person CHECK (approved_by <> ordered_by),   -- issuer_role.sql makes this a setting
  CHECK (person_id NOT IN (ordered_by, approved_by, produced_by, handed_over_by)),
  CHECK ((status = 'ended') = (ended_at IS NOT NULL AND end_reason IS NOT NULL)),
  CHECK (status <> 'active' OR (handed_over_at IS NOT NULL AND id_check IS NOT NULL AND chip_bidx IS NOT NULL)),
  CHECK (destroyed_at IS NULL OR status = 'ended')
);
CREATE INDEX ix_card_person ON issued_card (person_id);
CREATE INDEX ix_card_end    ON issued_card (valid_to) WHERE status = 'active';

-- Last day of the employment or assignment that applies on a given date.
-- 'infinity' = no end date, empty = neither employed nor assigned.
CREATE FUNCTION work_ends(p_person bigint, p_at timestamptz) RETURNS timestamptz LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT max(e) FROM (
    SELECT CASE WHEN valid_to IS NULL THEN 'infinity'::timestamptz
                ELSE (valid_to + 1)::timestamp AT TIME ZONE 'Europe/Stockholm' END AS e
      FROM employment WHERE person_id = p_person
       AND valid_from <= (p_at AT TIME ZONE 'Europe/Stockholm')::date
       AND (valid_to IS NULL OR valid_to >= (p_at AT TIME ZONE 'Europe/Stockholm')::date)
    UNION ALL
    SELECT valid_to FROM external_assignment
     WHERE person_id = p_person AND status = 1 AND valid_from <= p_at AND valid_to > p_at) x;
$$;

-- Default end: the design's time (24 months) or the end of the employment, whichever comes first
CREATE FUNCTION card_end(p_person bigint, p_design int, p_from timestamptz) RETURNS timestamptz LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN work_ends(p_person, p_from) IS NOT NULL
    THEN LEAST(p_from + make_interval(months => max_months), work_ends(p_person, p_from)) END
    FROM card_design WHERE id = p_design;
$$;

CREATE FUNCTION protect_card() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE lim timestamptz;
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.kind := (SELECT kind FROM card_design WHERE id = NEW.design_id);     -- always from the design, never typed in
    lim := card_end(NEW.person_id, NEW.design_id, NEW.valid_from);
    IF lim IS NULL THEN RAISE EXCEPTION 'The person has no employment or assignment on that date'; END IF;
    IF NEW.valid_to > lim THEN RAISE EXCEPTION 'The card cannot last beyond %', lim::date; END IF;
    IF NOT EXISTS (SELECT 1 FROM person_photo WHERE id = NEW.photo_id AND person_id = NEW.person_id AND status = 'approved') THEN
      RAISE EXCEPTION 'An approved photo of the same person is required'; END IF;
    RETURN NEW;
  END IF;
  IF (NEW.person_id, NEW.card_no, NEW.credential_id, NEW.photo_id, NEW.design_id, NEW.kind, NEW.printed_enc, NEW.printed_valid_to, NEW.valid_from)
     IS DISTINCT FROM (OLD.person_id, OLD.card_no, OLD.credential_id, OLD.photo_id, OLD.design_id, OLD.kind, OLD.printed_enc, OLD.printed_valid_to, OLD.valid_from)
     OR (OLD.chip_bidx IS NOT NULL AND NEW.chip_bidx IS DISTINCT FROM OLD.chip_bidx) THEN
    RAISE EXCEPTION 'A card cannot be rewritten; issue a new one'; END IF;
  IF NEW.valid_to > OLD.valid_to THEN RAISE EXCEPTION 'A card cannot be extended; issue a new one'; END IF;
  IF NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN
     (('ordered','approved'),('approved','produced'),('produced','active'),
      ('ordered','ended'),('approved','ended'),('produced','ended'),('active','ended')) THEN
    RAISE EXCEPTION 'A card cannot go from % to %', OLD.status, NEW.status; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_protect BEFORE INSERT OR UPDATE ON issued_card FOR EACH ROW EXECUTE FUNCTION protect_card();

-- The credential always follows the card. credential.status: 1 = active, 0 = not active
CREATE FUNCTION follow_card() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  UPDATE credential SET status = CASE WHEN NEW.status = 'active' THEN 1 ELSE 0 END, valid_to = NEW.valid_to
   WHERE id = NEW.credential_id;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_follow AFTER INSERT OR UPDATE OF status, valid_to ON issued_card
  FOR EACH ROW EXECUTE FUNCTION follow_card();

-- An earlier end date at work shortens the cards at once. A later one never extends them.
CREATE FUNCTION shorten_cards() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c record; lim timestamptz;
BEGIN
  FOR c IN SELECT * FROM issued_card WHERE person_id = OLD.person_id AND status <> 'ended' FOR UPDATE LOOP
    lim := work_ends(c.person_id, GREATEST(now(), c.valid_from));
    IF lim IS NULL THEN
      UPDATE issued_card SET status = 'ended', ended_at = now(),
             end_reason = CASE WHEN c.status = 'active' THEN 'left' ELSE 'cancelled' END WHERE id = c.id;
    ELSIF lim < c.valid_to THEN UPDATE issued_card SET valid_to = lim WHERE id = c.id;
    END IF;
  END LOOP;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_cards AFTER UPDATE OR DELETE ON employment          FOR EACH ROW EXECUTE FUNCTION shorten_cards();
CREATE TRIGGER trg_cards AFTER UPDATE OR DELETE ON external_assignment FOR EACH ROW EXECUTE FUNCTION shorten_cards();

------------------------------------------------- The steps, one function each
CREATE FUNCTION need_card_right(p_class text, p_action text, p_person bigint) RETURNS bigint LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF me() IS NULL OR NOT may_person(p_class, p_action, p_person) THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF me() = p_person THEN RAISE EXCEPTION 'Nobody can handle their own card or photo'; END IF;
  RETURN me();
END $$;

CREATE FUNCTION review_photo(p_photo bigint, p_ok boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE f person_photo; u bigint;
BEGIN
  SELECT * INTO f FROM person_photo WHERE id = p_photo FOR UPDATE;
  u := need_card_right('photo', 'update', f.person_id);
  IF f.status <> 'new' THEN RAISE EXCEPTION 'The photo is already reviewed'; END IF;
  UPDATE person_photo SET status = CASE WHEN p_ok THEN 'approved' ELSE 'rejected' END,
         approved_by = CASE WHEN p_ok THEN u END WHERE id = p_photo;
END $$;

-- Leave p_valid_to empty to get the default end date
CREATE FUNCTION order_card(p_id bigint, p_credential_id bigint, p_card_no text, p_person bigint, p_design int, p_photo bigint,
  p_printed_enc bytea, p_key_id smallint, p_valid_from timestamptz DEFAULT now(), p_valid_to timestamptz DEFAULT NULL)
RETURNS timestamptz LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_card_right('card', 'create', p_person); e timestamptz; ty smallint;
BEGIN
  SELECT credential_type_id INTO ty FROM card_design WHERE id = p_design AND active;
  IF ty IS NULL THEN RAISE EXCEPTION 'Unknown or inactive card design'; END IF;
  e := COALESCE(p_valid_to, card_end(p_person, p_design, p_valid_from));
  IF e IS NULL THEN RAISE EXCEPTION 'The person has no employment or assignment on that date'; END IF;
  INSERT INTO credential (id, public_ref, person_id, type_id, status, valid_to, alg_id, key_id)
  VALUES (p_credential_id, gen_random_uuid(), p_person, ty, 0, e, 1, p_key_id);
  INSERT INTO issued_card (id, card_no, person_id, credential_id, design_id, photo_id, printed_enc, key_id,
    valid_from, valid_to, printed_valid_to, ordered_by)
  VALUES (p_id, p_card_no, p_person, p_credential_id, p_design, p_photo, p_printed_enc, p_key_id,
    p_valid_from, e, ((e - interval '1 second') AT TIME ZONE 'Europe/Stockholm')::date, u);
  RETURN e;
END $$;

CREATE FUNCTION approve_card(p_card bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  u := need_card_right('card', 'update', c.person_id);
  IF u = c.ordered_by THEN RAISE EXCEPTION 'A second person must approve the card'; END IF;
  UPDATE issued_card SET status = 'approved', approved_by = u WHERE id = p_card;
END $$;

CREATE FUNCTION card_produced(p_card bigint, p_chip_bidx bytea, p_key_version smallint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint;
BEGIN
  u := need_card_right('card', 'update', (SELECT person_id FROM issued_card WHERE id = p_card));
  IF p_chip_bidx IS NULL OR p_key_version IS NULL THEN RAISE EXCEPTION 'Chip and key version are required'; END IF;
  UPDATE issued_card SET status = 'produced', produced_by = u, chip_bidx = p_chip_bidx, chip_key_version = p_key_version
   WHERE id = p_card;
END $$;

-- The card starts to work only here, after an ID check. An older card of the same type stops.
CREATE FUNCTION hand_over_card(p_card bigint, p_id_check text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint; ty smallint;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card;
  u := need_card_right('card', 'update', c.person_id);
  IF p_id_check IS NULL THEN RAISE EXCEPTION 'An ID check is required'; END IF;
  PERFORM 1 FROM person WHERE id = c.person_id FOR UPDATE;
  IF now() >= c.valid_to OR work_ends(c.person_id, GREATEST(now(), c.valid_from)) IS NULL THEN
    RAISE EXCEPTION 'The card is no longer valid'; END IF;
  IF EXISTS (SELECT 1 FROM person_block WHERE person_id = c.person_id AND lifted_at IS NULL) THEN
    RAISE EXCEPTION 'The person is blocked'; END IF;
  SELECT credential_type_id INTO ty FROM card_design WHERE id = c.design_id;
  UPDATE issued_card o SET status = 'ended', ended_at = now(), end_reason = 'replaced'
    FROM card_design d WHERE d.id = o.design_id AND d.credential_type_id = ty
     AND o.person_id = c.person_id AND o.status = 'active' AND o.id <> c.id;
  UPDATE issued_card SET status = 'active', handed_over_by = u, handed_over_at = now(), id_check = p_id_check WHERE id = p_card;
END $$;

-- Stop a card at once. A card in use ends as lost, stolen, damaged or returned; one on its way can only be cancelled.
-- The other end reasons are set by the system. security_reports.sql adds the rule for held cards.
CREATE FUNCTION end_card(p_card bigint, p_reason text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  PERFORM need_card_right('card', 'update', c.person_id);
  IF c.status = 'active' AND (p_reason IN ('lost','stolen','damaged','returned')) IS NOT TRUE THEN
    RAISE EXCEPTION 'A card in use is stopped as lost, stolen, damaged or returned'; END IF;
  IF c.status IN ('ordered','approved','produced') AND p_reason IS DISTINCT FROM 'cancelled' THEN
    RAISE EXCEPTION 'A card that is not handed over can only be cancelled'; END IF;
  UPDATE issued_card SET status = 'ended', ended_at = now(), end_reason = p_reason WHERE id = p_card AND status <> 'ended';
  IF NOT FOUND THEN RAISE EXCEPTION 'The card has already ended'; END IF;
END $$;
CREATE FUNCTION card_destroyed(p_card bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM need_card_right('card', 'update', (SELECT person_id FROM issued_card WHERE id = p_card));
  UPDATE issued_card SET destroyed_at = now() WHERE id = p_card AND destroyed_at IS NULL;
END $$;

-- Is this card good right now? Says nothing about which doors it opens.
CREATE FUNCTION card_result(p_credential_ref uuid) RETURNS text LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((SELECT CASE
      WHEN c.status = 'ended'   THEN c.end_reason
      WHEN c.status <> 'active' THEN 'not_handed_over'
      WHEN now() < c.valid_from THEN 'not_started'
      WHEN now() >= c.valid_to  THEN 'expired'
      WHEN EXISTS (SELECT 1 FROM person_block b WHERE b.person_id = c.person_id AND b.lifted_at IS NULL) THEN 'blocked'
      ELSE 'ok' END
    FROM issued_card c JOIN credential k ON k.id = c.credential_id WHERE k.public_ref = p_credential_ref), 'unknown');
$$;

-- Nightly job: closes cards whose date has passed. They already stopped working by then.
CREATE FUNCTION end_expired_cards() RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n int;
BEGIN
  UPDATE issued_card SET status = 'ended', ended_at = now(), end_reason = 'expired' WHERE status <> 'ended' AND now() >= valid_to;
  GET DIAGNOSTICS n = ROW_COUNT; RETURN n;
END $$;

-------------------------------- UUID, date, actor and history, as everywhere
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['person_photo','card_design','issued_card'] LOOP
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
END $$;

CREATE VIEW cards_ending WITH (security_invoker = true) AS
SELECT id, card_no, person_id, valid_to FROM issued_card WHERE status = 'active' AND valid_to < now() + interval '60 days';

------------------------------------------------------------------ Row rules
ALTER TABLE person_photo ENABLE ROW LEVEL SECURITY;
ALTER TABLE issued_card  ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON person_photo FOR SELECT TO app_user USING (person_id = me() OR may_person('photo','read',person_id));
CREATE POLICY p_add  ON person_photo FOR INSERT TO app_admin
  WITH CHECK (status = 'new' AND person_id <> me() AND may_person('photo','create',person_id));
CREATE POLICY p_read ON issued_card  FOR SELECT TO app_user USING (person_id = me() OR may_person('card','read',person_id));
REVOKE ALL ON person_photo, card_design, issued_card FROM PUBLIC;
GRANT SELECT ON person_photo, card_design, issued_card, cards_ending TO app_user;
GRANT INSERT ON person_photo TO app_admin;
REVOKE ALL ON FUNCTION need_card_right(text,text,bigint), work_ends(bigint,timestamptz), card_end(bigint,int,timestamptz),
  review_photo(bigint,boolean), order_card(bigint,bigint,text,bigint,int,bigint,bytea,smallint,timestamptz,timestamptz),
  approve_card(bigint), card_produced(bigint,bytea,smallint), hand_over_card(bigint,text), end_card(bigint,text),
  card_destroyed(bigint), card_result(uuid), end_expired_cards() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION review_photo(bigint,boolean), order_card(bigint,bigint,text,bigint,int,bigint,bytea,smallint,timestamptz,timestamptz),
  approve_card(bigint), card_produced(bigint,bytea,smallint), hand_over_card(bigint,text), end_card(bigint,text), card_destroyed(bigint) TO app_admin;
GRANT EXECUTE ON FUNCTION card_result(uuid), end_expired_cards() TO app_sync;
COMMIT;
