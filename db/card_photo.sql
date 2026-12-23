-- Documentation: card_photo.md
-- CENTRAL database: pictures taken or imported at the desk, and the choice between the stored picture and a new one (PostgreSQL 15+)
-- Run after guest_scan.sql, as the owner of the tables. Set app.actor_id first: the new right of the role is stamped and logged.
BEGIN;

--------------------------------------------------------------- The picture
ALTER TABLE person_photo
  ADD source      varchar(6)  NOT NULL DEFAULT 'import' CHECK (source IN ('camera','import')),
  ADD taken_by    bigint      REFERENCES person(id),   -- who took or imported it; empty for older rows
  ADD replaced_at timestamptz,                         -- when a newer picture was approved
  ADD deleted_at  timestamptz,                         -- the image is gone; the row stays, since old cards refer to it
  ALTER image_enc DROP NOT NULL,
  ADD CONSTRAINT photo_deleted CHECK ((image_enc IS NULL) = (deleted_at IS NOT NULL)),
  ADD CONSTRAINT photo_not_own CHECK (taken_by <> person_id);
-- One stored picture and one that waits, per person
CREATE UNIQUE INDEX ux_photo_stored  ON person_photo (person_id) WHERE status = 'approved' AND replaced_at IS NULL;
CREATE UNIQUE INDEX ux_photo_waiting ON person_photo (person_id) WHERE status = 'new';

-- Can a card with this picture be printed? A guest's card has none.
CREATE FUNCTION photo_ready(p_photo bigint, p_visit bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT p_visit IS NOT NULL OR EXISTS (SELECT 1 FROM person_photo WHERE id = p_photo AND status = 'approved' AND deleted_at IS NULL);
$$;

-- May I approve or reject this new picture? Not of myself, and not when I took it, while cards need a second person.
-- A picture on a held card waits for a full admin.
CREATE FUNCTION may_review_photo(p_photo bigint) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT COALESCE((SELECT f.status = 'new' AND f.person_id <> me() AND may_person('photo', 'update', f.person_id)
       AND NOT (f.taken_by IS NOT DISTINCT FROM me() AND (h.held OR needs_second('card_order')))
       AND (NOT h.held OR is_full_admin_for(f.person_id))
    FROM person_photo f, LATERAL (SELECT EXISTS (SELECT 1 FROM issued_card WHERE photo_id = f.id AND held AND status = 'ordered') AS held) h
   WHERE f.id = p_photo), false);
$$;

-- Makes a new picture the stored one. Not for direct use: the callers check who may do it.
CREATE FUNCTION store_photo(p_photo bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE p bigint := (SELECT person_id FROM person_photo WHERE id = p_photo);
BEGIN
  UPDATE person_photo SET replaced_at = now(), delete_after = current_date + 30
   WHERE person_id = p AND status = 'approved' AND replaced_at IS NULL;
  UPDATE person_photo SET status = 'approved', approved_by = me(), delete_after = 'infinity' WHERE id = p_photo;
END $$;

-- The desk has said OK to a picture. It waits for someone else, unless the setting card_order is off.
-- p_ref is the row's public_ref: the application needs it first, since it is part of the encryption.
-- p_card puts it on a card that is not printed yet; for a new card, give the picture to order_card() instead.
CREATE FUNCTION add_photo(p_id bigint, p_ref uuid, p_person bigint, p_image_enc bytea, p_key_id smallint, p_source text,
  p_card bigint DEFAULT NULL) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE u bigint := need_card_right('photo', 'create', p_person); old bigint;      -- never your own picture
BEGIN
  IF is_guest(p_person) THEN RAISE EXCEPTION 'No picture is taken of a guest'; END IF;
  PERFORM 1 FROM person WHERE id = p_person FOR UPDATE;
  IF p_card IS NOT NULL AND NOT EXISTS (SELECT 1 FROM issued_card WHERE id = p_card AND person_id = p_person AND status IN ('ordered','approved')) THEN
    RAISE EXCEPTION 'No such card, or it is already printed'; END IF;
  -- An earlier new picture was not good enough. Nothing needs it.
  UPDATE person_photo SET status = 'rejected', image_enc = NULL, deleted_at = now() WHERE person_id = p_person AND status = 'new' RETURNING id INTO old;
  INSERT INTO person_photo (id, public_ref, person_id, image_enc, key_id, mime_type, taken_at, source, taken_by, delete_after)
  VALUES (p_id, p_ref, p_person, p_image_enc, p_key_id, 'image/jpeg', now(), p_source, u, current_date + 30);
  UPDATE issued_card SET photo_id = p_id WHERE status IN ('ordered','approved') AND (id = p_card OR photo_id = old);
  IF may_review_photo(p_id) THEN PERFORM store_photo(p_id); END IF;                -- only when no second person is needed
  RETURN (SELECT status FROM person_photo WHERE id = p_id);
END $$;
DROP POLICY p_add ON person_photo;                     -- only through add_photo()
REVOKE INSERT ON person_photo FROM app_admin;

-- Approve or reject a new picture on its own. A rejected one is deleted at once, and its card goes back to the stored one.
CREATE OR REPLACE FUNCTION review_photo(p_photo bigint, p_ok boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE f person_photo; s bigint;
BEGIN
  SELECT * INTO f FROM person_photo WHERE id = p_photo FOR UPDATE;
  PERFORM need_card_right('photo', 'update', f.person_id);
  IF f.status <> 'new' THEN RAISE EXCEPTION 'The picture is already reviewed'; END IF;
  IF p_ok IS NULL THEN RAISE EXCEPTION 'Answer yes or no'; END IF;
  IF NOT may_review_photo(p_photo) THEN RAISE EXCEPTION 'Someone else must approve the picture'; END IF;
  IF p_ok THEN PERFORM store_photo(p_photo); RETURN; END IF;
  UPDATE person_photo SET status = 'rejected', image_enc = NULL, deleted_at = now() WHERE id = p_photo;
  SELECT id INTO s FROM person_photo WHERE person_id = f.person_id AND status = 'approved' AND replaced_at IS NULL;
  UPDATE issued_card SET photo_id = s WHERE s IS NOT NULL AND photo_id = p_photo AND status IN ('ordered','approved');
END $$;

--------------------------------------------------------------- The card
-- As in guests.sql, but the picture may be new at the order, and may change until the print. It must be approved by then.
CREATE OR REPLACE FUNCTION protect_card() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE lim timestamptz;
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.kind := (SELECT kind FROM card_design WHERE id = NEW.design_id);     -- always from the design, never typed in
    lim := card_end(NEW.person_id, NEW.design_id, NEW.valid_from);
    IF lim IS NULL THEN RAISE EXCEPTION 'The person has no employment, assignment or visit on that date'; END IF;
    IF NEW.valid_to > lim THEN RAISE EXCEPTION 'The card cannot last beyond %', lim::date; END IF;
    IF NEW.visit_id IS NOT NULL THEN
      IF NEW.kind <> 'id' OR NOT EXISTS (SELECT 1 FROM guest_visit WHERE id = NEW.visit_id AND person_id = NEW.person_id
                                            AND arrived_at IS NOT NULL AND ended_at IS NULL) THEN
        RAISE EXCEPTION 'A guest card needs a visit that is going on'; END IF;
    ELSIF is_guest(NEW.person_id) THEN RAISE EXCEPTION 'A guest only gets a guest card, from order_guest_card()';
    ELSIF NOT EXISTS (SELECT 1 FROM person_photo WHERE id = NEW.photo_id AND person_id = NEW.person_id
                         AND status IN ('new','approved') AND replaced_at IS NULL) THEN
      RAISE EXCEPTION 'A new or stored picture of the same person is required'; END IF;
    RETURN NEW;
  END IF;
  IF (NEW.person_id, NEW.card_no, NEW.credential_id, NEW.visit_id, NEW.design_id, NEW.kind, NEW.printed_enc, NEW.printed_valid_to, NEW.valid_from)
     IS DISTINCT FROM (OLD.person_id, OLD.card_no, OLD.credential_id, OLD.visit_id, OLD.design_id, OLD.kind, OLD.printed_enc, OLD.printed_valid_to, OLD.valid_from)
     OR (OLD.chip_bidx IS NOT NULL AND NEW.chip_bidx IS DISTINCT FROM OLD.chip_bidx) THEN
    RAISE EXCEPTION 'A card cannot be rewritten; issue a new one'; END IF;
  IF NEW.photo_id IS DISTINCT FROM OLD.photo_id AND (OLD.status NOT IN ('ordered','approved')
     OR NOT EXISTS (SELECT 1 FROM person_photo WHERE id = NEW.photo_id AND person_id = NEW.person_id AND status IN ('new','approved'))) THEN
    RAISE EXCEPTION 'The picture can only be changed before the card is printed'; END IF;
  IF NEW.status = 'produced' AND OLD.status = 'approved' AND NOT photo_ready(NEW.photo_id, NEW.visit_id) THEN
    RAISE EXCEPTION 'Someone must approve the picture before the card is printed'; END IF;
  IF NEW.valid_to > OLD.valid_to THEN RAISE EXCEPTION 'A card cannot be extended; issue a new one'; END IF;
  IF NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN
     (('ordered','approved'),('approved','produced'),('produced','active'),
      ('ordered','ended'),('approved','ended'),('produced','ended'),('active','ended')) THEN
    RAISE EXCEPTION 'A card cannot go from % to %', OLD.status, NEW.status; END IF;
  -- The host says they do not know the guest: the card is not printed and not handed over
  IF NEW.status <> OLD.status AND NEW.status IN ('produced','active')
     AND EXISTS (SELECT 1 FROM guest_visit WHERE id = NEW.visit_id AND host_answer = 'denied') THEN
    RAISE EXCEPTION 'The person visited does not know this guest'; END IF;
  RETURN NEW;
END $$;

-- As before, plus the picture
CREATE OR REPLACE FUNCTION card_print_data(p_card bigint) RETURNS jsonb LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; r jsonb;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card;
  PERFORM need_card_right('card', 'update', c.person_id);
  IF c.status <> 'approved' THEN RAISE EXCEPTION 'Only an approved card can be printed'; END IF;
  IF NOT photo_ready(c.photo_id, c.visit_id) THEN RAISE EXCEPTION 'Someone must approve the picture before the card is printed'; END IF;
  SELECT jsonb_build_object('design', d.code, 'version', d.version, 'layout', d.layout,
      'site', l.name, 'site_code', l.code, 'card_no', c.card_no, 'valid_to', c.printed_valid_to,
      'qr_ref', c.qr_ref, 'photo_id', c.photo_id, 'text_enc', encode(c.printed_enc, 'base64'), 'key_id', c.key_id,
      'zones', (SELECT jsonb_agg(CASE WHEN strpos(c.printed_zones, z.letter) > 0
                  THEN jsonb_build_object('mark', z.letter, 'fill', z.fill, 'ink', z.ink)
                  ELSE jsonb_build_object('mark', '–', 'fill', '#FFFFFF', 'ink', '#6A747D') END ORDER BY z.sort_order)
                FROM card_zone z WHERE z.active OR strpos(c.printed_zones, z.letter) > 0))
    INTO r FROM card_design d, location l WHERE d.id = c.design_id AND l.id = c.site_id;
  RETURN r;
END $$;

-- As in guests.sql, plus a new picture, which is approved in the same step. p_photo is the picture the approver was shown.
-- It must be given when the picture is new, so that one that was changed in the meantime is never approved unseen.
DROP FUNCTION approve_card(bigint);
CREATE FUNCTION approve_card(p_card bigint, p_photo bigint DEFAULT NULL) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint; v guest_visit;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  u := need_card_right('card', 'update', c.person_id);       -- never your own card
  IF c.status <> 'ordered' THEN RAISE EXCEPTION 'Only an ordered card can be approved'; END IF;
  IF u = c.ordered_by AND needs_second(CASE WHEN c.visit_id IS NULL THEN 'card_order' ELSE 'guest' END) THEN
    RAISE EXCEPTION 'A second person must approve the card'; END IF;
  IF c.photo_id IS DISTINCT FROM p_photo AND EXISTS (SELECT 1 FROM person_photo WHERE id = c.photo_id AND status = 'new') THEN
    RAISE EXCEPTION 'The card has a new picture. Look at it before you approve'; END IF;
  IF c.held AND (u = c.held_by OR NOT is_full_admin_for(c.person_id)) THEN
    RAISE EXCEPTION 'The card is held: an admin other than the one who held it must approve it'; END IF;
  IF c.visit_id IS NOT NULL THEN
    SELECT * INTO v FROM guest_visit WHERE id = c.visit_id FOR UPDATE;
    IF v.ended_at IS NOT NULL OR now() >= v.ends THEN RAISE EXCEPTION 'The visit has ended'; END IF;
    IF EXISTS (SELECT 1 FROM guest_visit_zone z WHERE z.visit_id = v.id AND NOT may_give_zone(z.zone_id, v.location_id, false)) THEN
      RAISE EXCEPTION 'You cannot give a guest access to that zone'; END IF;
    INSERT INTO access_right (person_id, zone_id, location_id, valid_from, valid_to, approved_by)
    SELECT v.person_id, z.zone_id, v.location_id, now(), v.ends, current_setting('app.actor_id')::bigint
      FROM guest_visit_zone z WHERE z.visit_id = v.id
       AND NOT EXISTS (SELECT 1 FROM access_right a WHERE a.person_id = v.person_id AND a.zone_id = z.zone_id
                        AND a.location_id = v.location_id AND a.revoked_at IS NULL AND a.valid_to >= v.ends);    -- a replaced card
  END IF;
  UPDATE issued_card SET status = 'approved', approved_by = u, held = false WHERE id = p_card;    -- held_by stays, as a record
  IF may_review_photo(c.photo_id) THEN PERFORM store_photo(c.photo_id); END IF;    -- otherwise the picture waits for someone else
END $$;

------------------------------------------------------------ Old pictures
-- Nightly job: deletes the image of pictures that were replaced, or never approved, more than 30 days ago. A picture on
-- a card that has not ended is kept.
CREATE FUNCTION delete_old_photos() RETURNS int LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n int;
BEGIN
  UPDATE person_photo f SET status = CASE WHEN status = 'new' THEN 'rejected' ELSE status END, image_enc = NULL, deleted_at = now()
   WHERE deleted_at IS NULL AND delete_after < current_date
     AND NOT EXISTS (SELECT 1 FROM issued_card c WHERE c.photo_id = f.id AND c.status <> 'ended');
  GET DIAGNOSTICS n = ROW_COUNT; RETURN n;
END $$;

-- An issuer already approves other people's card orders, and a new picture now comes with them
INSERT INTO data_role_permission (role_id, class_code, action) SELECT id, 'photo', 'update' FROM data_role WHERE code = 'issuer';

REVOKE ALL ON FUNCTION photo_ready(bigint,bigint), may_review_photo(bigint), store_photo(bigint), approve_card(bigint,bigint),
  add_photo(bigint,uuid,bigint,bytea,smallint,text,bigint), delete_old_photos() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION may_review_photo(bigint), approve_card(bigint,bigint), add_photo(bigint,uuid,bigint,bytea,smallint,text,bigint) TO app_admin;
GRANT EXECUTE ON FUNCTION delete_old_photos() TO app_sync;
COMMIT;
