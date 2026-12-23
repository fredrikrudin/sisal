-- Documentation: consent_reply.md
-- CENTRAL database: consent for a card by replying to an e-mail, an option that is off from the start (PostgreSQL 15+)
-- Run after card_photo.sql, as the owner of the tables. Set app.actor_id first: the settings row is stamped.
--
-- The application reads the mailbox and decides what a reply means (web/sisal_web/replies.py). The rules about which
-- mail, which sender and how long are here too. No address and no words from a reply are saved.
BEGIN;

CREATE TABLE consent_reply_mail (                     -- exactly one row: the address and its mailbox (IMAP)
  id           boolean      PRIMARY KEY DEFAULT true CHECK (id),
  enabled      boolean      NOT NULL DEFAULT false,
  address      varchar(254),                          -- where replies go
  host         varchar(253),
  port         int          NOT NULL DEFAULT 993 CHECK (port BETWEEN 1 AND 65535),
  security     varchar(8)   NOT NULL DEFAULT 'tls' CHECK (security IN ('starttls','tls')),    -- never plain text
  username     varchar(200),
  password_enc bytea,
  key_id       smallint,
  valid_days   int          NOT NULL DEFAULT 14 CHECK (valid_days BETWEEN 1 AND 60),          -- how long a yes counts
  CHECK (NOT enabled OR num_nulls(address, host, username, password_enc) = 0),
  CHECK (password_enc IS NULL OR key_id IS NOT NULL)
);
-- A new server or user is never sent the old one's password: give it again in the same UPDATE
CREATE FUNCTION protect_reply_mail() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.host, NEW.username) IS DISTINCT FROM (OLD.host, OLD.username) AND NEW.password_enc IS NOT DISTINCT FROM OLD.password_enc THEN
    NEW.password_enc := NULL; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_protect BEFORE UPDATE ON consent_reply_mail FOR EACH ROW EXECUTE FUNCTION protect_reply_mail();

CREATE TABLE consent_reply_ref (                      -- one row for each consent mail that can be answered by a reply
  secret_hash bytea       PRIMARY KEY CHECK (length(secret_hash) = 32),      -- SHA-256 of the reference in the subject
  card_id     bigint      NOT NULL REFERENCES issued_card(id) ON DELETE CASCADE,
  channel     varchar(5)  NOT NULL DEFAULT 'email' CHECK (channel IN ('email')),   -- 'sms' is not built; add it here
  sender_bidx bytea       NOT NULL CHECK (length(sender_bidx) = 32),         -- keyed hash of the address it was sent to
  text_sv     bigint      NOT NULL REFERENCES consent_text(id),              -- what the mail said, in both languages
  text_en     bigint      NOT NULL REFERENCES consent_text(id),
  sent_at     timestamptz NOT NULL DEFAULT now(),
  yes_until   timestamptz NOT NULL,
  used        boolean     NOT NULL DEFAULT false,     -- the card has had an answer since, in any way
  unclear     int         NOT NULL DEFAULT 0,         -- replies that could not be counted
  other_sender int        NOT NULL DEFAULT 0          -- replies with this reference from another address, which never count
);
CREATE INDEX ix_reply_card ON consent_reply_ref (card_id);

ALTER TABLE card_consent DROP CONSTRAINT card_consent_how_check,
  ADD CONSTRAINT card_consent_how_check CHECK (how IN ('desk','link','signed_in','reply'));
ALTER TABLE mail_log DROP CONSTRAINT mail_log_kind_check,
  ADD CONSTRAINT mail_log_kind_check CHECK (kind IN ('ticket','notice','cancelled','test','consent','reply'));

-- An older mail must not turn a later answer into a yes
CREATE FUNCTION use_reply_refs() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  UPDATE consent_reply_ref SET used = true WHERE card_id = NEW.card_id AND NOT used;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_reply_refs AFTER INSERT ON card_consent FOR EACH ROW EXECUTE FUNCTION use_reply_refs();

------------------------------------------------------------------ Sending: the desk
CREATE FUNCTION new_consent_reply_ref(p_card bigint, p_secret_hash bytea, p_sender_bidx bytea, p_version text, p_sv jsonb, p_en jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE s consent_reply_mail;
BEGIN
  PERFORM need_card_right('card', 'update', (SELECT person_id FROM issued_card WHERE id = p_card));
  SELECT * INTO s FROM consent_reply_mail;
  IF NOT s.enabled THEN RAISE EXCEPTION 'Consent by reply is turned off'; END IF;
  IF (SELECT status FROM issued_card WHERE id = p_card) = 'ended' THEN RAISE EXCEPTION 'The card has ended'; END IF;
  INSERT INTO consent_reply_ref (secret_hash, card_id, sender_bidx, text_sv, text_en, yes_until)
  VALUES (p_secret_hash, p_card, p_sender_bidx, keep_text(p_version, 'sv', p_sv), keep_text(p_version, 'en', p_en), now() + make_interval(days => s.valid_days));
  DELETE FROM consent_reply_ref WHERE card_id = p_card AND secret_hash NOT IN
    (SELECT secret_hash FROM consent_reply_ref WHERE card_id = p_card ORDER BY sent_at DESC LIMIT 10);
END $$;

-- For the desk: the latest mail that can still be answered with a yes
CREATE FUNCTION consent_reply_wait(p_card bigint) RETURNS TABLE (sent_at timestamptz, yes_until timestamptz, unclear int, other_sender int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM need_card_right('card', 'update', (SELECT person_id FROM issued_card WHERE id = p_card));
  RETURN QUERY SELECT r.sent_at, r.yes_until, r.unclear, r.other_sender FROM consent_reply_ref r
    WHERE r.card_id = p_card AND NOT r.used AND r.yes_until > now() AND (SELECT enabled FROM consent_reply_mail) ORDER BY r.sent_at DESC LIMIT 1;
END $$;

------------------------------------------------------------------ Receiving: the job that reads the mailbox
-- The card a reply belongs to. Empty = a wrong reference, another sender, or a card that has ended.
CREATE FUNCTION consent_reply_card(p_secret_hash bytea, p_sender_bidx bytea) RETURNS bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT c.id FROM consent_reply_ref r JOIN issued_card c ON c.id = r.card_id AND c.status <> 'ended' AND c.valid_to > now()
   WHERE r.secret_hash = p_secret_hash AND r.sender_bidx = p_sender_bidx AND (SELECT enabled FROM consent_reply_mail);
$$;

-- When consent_reply_card() is empty: note for the desk that a reply with the right reference came from another address, and
-- return the card, for the security log. Empty = the reference is wrong too, or the card has ended. The address is not saved.
CREATE FUNCTION consent_reply_from_other(p_secret_hash bytea) RETURNS bigint LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE consent_reply_ref r SET other_sender = r.other_sender + 1 FROM issued_card c
   WHERE r.secret_hash = p_secret_hash AND c.id = r.card_id AND c.status <> 'ended' AND c.valid_to > now()
     AND (SELECT enabled FROM consent_reply_mail) RETURNING c.id;
$$;

-- A clear reply. 'saved'; 'same' = that no was already saved; 'not_counted' = a yes that came too late or after another answer
CREATE FUNCTION answer_consent_by_reply(p_secret_hash bytea, p_sender_bidx bytea, p_gdpr boolean, p_ssl boolean, p_lang text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint := consent_reply_card(p_secret_hash, p_sender_bidx); r consent_reply_ref; a card_consent;
BEGIN
  IF i IS NULL THEN RAISE EXCEPTION 'The reference does not work, or the card has ended'; END IF;
  PERFORM 1 FROM issued_card WHERE id = i FOR UPDATE;           -- one answer at a time; add_consent() takes the same lock
  SELECT * INTO r FROM consent_reply_ref WHERE secret_hash = p_secret_hash;
  IF p_gdpr OR p_ssl THEN
    IF r.used OR r.yes_until <= now() THEN RETURN 'not_counted'; END IF;
  ELSE
    SELECT * INTO a FROM card_consent WHERE card_id = i ORDER BY id DESC LIMIT 1;
    IF a.id IS NOT NULL AND NOT (a.gdpr OR a.ssl) THEN RETURN 'same'; END IF;
  END IF;
  PERFORM add_consent(i, p_gdpr, p_ssl, CASE p_lang WHEN 'sv' THEN r.text_sv ELSE r.text_en END, 'reply', NULL);
  RETURN 'saved';
END $$;

-- A reply that could not be counted. Returns how many there have been to this mail; SISAL answers the first two.
CREATE FUNCTION unclear_consent_reply(p_secret_hash bytea, p_sender_bidx bytea) RETURNS int LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE consent_reply_ref SET unclear = unclear + 1 WHERE secret_hash = p_secret_hash AND sender_bidx = p_sender_bidx RETURNING unclear;
$$;

-- The outcome of SISAL's answer to a reply. The address is never saved.
CREATE FUNCTION log_reply_mail(p_card bigint, p_status text, p_error text) RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  INSERT INTO mail_log (kind, location_id, own_server, status, error)
  SELECT 'reply', c.site_id, COALESCE((SELECT own FROM smtp_for(c.site_id)), false), p_status, p_error FROM issued_card c WHERE c.id = p_card;
$$;

-- Every hour: forget the hashed addresses of cards that have ended
CREATE FUNCTION delete_old_reply_refs() RETURNS bigint LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  WITH d AS (DELETE FROM consent_reply_ref r USING issued_card c WHERE c.id = r.card_id AND (c.status = 'ended' OR c.valid_to <= now()) RETURNING 1)
  SELECT count(*) FROM d;
$$;

------------------------------------------- UUID, date, actor and history for the settings
ALTER TABLE consent_reply_mail
  ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  ADD created_at timestamptz NOT NULL,
  ADD created_by bigint NOT NULL REFERENCES actor(id),
  ADD updated_at timestamptz,
  ADD updated_by bigint REFERENCES actor(id),
  ADD row_version int NOT NULL;
CREATE TRIGGER trg_stamp   BEFORE INSERT OR UPDATE ON consent_reply_mail FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_history AFTER  INSERT OR UPDATE ON consent_reply_mail FOR EACH ROW EXECUTE FUNCTION log_change();
INSERT INTO consent_reply_mail DEFAULT VALUES;

------------------------------------------------------------------ Row rules
ALTER TABLE consent_reply_mail ENABLE ROW LEVEL SECURITY;
ALTER TABLE consent_reply_ref  ENABLE ROW LEVEL SECURITY;       -- no policy: only the functions read it
CREATE POLICY p_all ON consent_reply_mail FOR ALL    TO app_admin USING (may_everywhere('admin', 'update'));
CREATE POLICY p_job ON consent_reply_mail FOR SELECT TO app_sync  USING (true);
REVOKE ALL ON consent_reply_mail, consent_reply_ref FROM PUBLIC;
-- An admin can write the password but not read it. Only the job that signs in to the mailbox can.
GRANT SELECT (id, public_ref, enabled, address, host, port, security, username, valid_days),
      UPDATE (enabled, address, host, port, security, username, password_enc, key_id, valid_days) ON consent_reply_mail TO app_admin;
GRANT SELECT ON consent_reply_mail TO app_sync;

REVOKE ALL ON FUNCTION use_reply_refs(), new_consent_reply_ref(bigint,bytea,bytea,text,jsonb,jsonb), consent_reply_wait(bigint),
  consent_reply_card(bytea,bytea), answer_consent_by_reply(bytea,bytea,boolean,boolean,text), unclear_consent_reply(bytea,bytea),
  consent_reply_from_other(bytea), log_reply_mail(bigint,text,text), delete_old_reply_refs() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION new_consent_reply_ref(bigint,bytea,bytea,text,jsonb,jsonb), consent_reply_wait(bigint) TO app_admin;
GRANT EXECUTE ON FUNCTION consent_reply_card(bytea,bytea), answer_consent_by_reply(bytea,bytea,boolean,boolean,text),
  unclear_consent_reply(bytea,bytea), consent_reply_from_other(bytea), log_reply_mail(bigint,text,text), delete_old_reply_refs() TO app_sync;
COMMIT;
