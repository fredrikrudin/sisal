-- Documentation: consent.md
-- CENTRAL database: the holder's consent for a card, and the notice that use of SISAL is logged (PostgreSQL 15+)
-- Run after guests.sql, as the owner of the tables. Set app.actor_id first: the settings row is stamped.
--
-- Consent has two parts, each with a yes or no of its own: gdpr (personal data) and ssl (register check and special
-- personal investigation, säkerhetsskyddslagen 2018:585, chapter 3, section 18). A card is handed over only with the parts
-- that consent_policy requires. Answers are added, never changed; the last one counts.
BEGIN;

CREATE TABLE consent_policy (                         -- exactly one row
  id            boolean PRIMARY KEY DEFAULT true CHECK (id),
  gdpr_required boolean NOT NULL DEFAULT true,
  ssl_required  boolean NOT NULL DEFAULT true
);

CREATE TABLE consent_text (                           -- exactly what people saw. No personal data
  id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version varchar(40) NOT NULL,
  lang    char(2)     NOT NULL CHECK (lang IN ('sv','en')),
  body    jsonb       NOT NULL,
  hash    bytea       NOT NULL UNIQUE                 -- so the same text is kept once, see keep_text()
);

CREATE TABLE card_consent (                           -- goes with the card, and is deleted with it
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  card_id     bigint      NOT NULL REFERENCES issued_card(id) ON DELETE CASCADE,
  answered_at timestamptz NOT NULL DEFAULT now(),
  gdpr        boolean     NOT NULL,
  ssl         boolean     NOT NULL,
  withdrawn   boolean     NOT NULL,                   -- two noes after a yes
  text_id     bigint      NOT NULL REFERENCES consent_text(id),
  how         varchar(9)  NOT NULL CHECK (how IN ('desk','link','signed_in')),
  witness_id  bigint      REFERENCES person(id),      -- who was at the desk
  by_other    varchar(9)  CHECK (by_other IN ('signed_in','address')),   -- by link: a sign that it was not the holder, see link_doubt()
  CHECK ((how = 'desk') = (witness_id IS NOT NULL)),
  CHECK (NOT withdrawn OR NOT (gdpr OR ssl))
);
CREATE INDEX ix_consent_card ON card_consent (card_id, id DESC);

CREATE TABLE consent_link (                           -- links in e-mail and QR codes. Only the SHA-256 of the secret
  secret_hash bytea       PRIMARY KEY CHECK (length(secret_hash) = 32),
  card_id     bigint      NOT NULL REFERENCES issued_card(id) ON DELETE CASCADE,
  created_at  timestamptz NOT NULL DEFAULT now(),
  made_by     bigint      REFERENCES admin_account(id),     -- the admin who asked for it, and their address: they could answer
  made_from   inet                                          -- in the holder's place. Both empty when SISAL sent it by itself
);
CREATE INDEX ix_link_card ON consent_link (card_id);

CREATE TABLE system_notice_read (                     -- who has read that use of SISAL is logged (NIS2)
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  person_id        bigint      NOT NULL REFERENCES person(id),
  admin_account_id bigint      REFERENCES admin_account(id),      -- empty for an ordinary login
  text_id          bigint      NOT NULL REFERENCES consent_text(id),
  read_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_notice_person ON system_notice_read (person_id, id DESC);

-- Proof must not be rewritten
CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Answers and texts are never changed; add a new one'; END $$;
CREATE TRIGGER trg_fixed BEFORE UPDATE ON consent_text       FOR EACH ROW EXECUTE FUNCTION refuse_change();
CREATE TRIGGER trg_fixed BEFORE UPDATE ON card_consent       FOR EACH ROW EXECUTE FUNCTION refuse_change();
CREATE TRIGGER trg_fixed BEFORE UPDATE ON system_notice_read FOR EACH ROW EXECUTE FUNCTION refuse_change();

------------------------------------------------------------------ Answers
CREATE FUNCTION keep_text(p_version text, p_lang text, p_body jsonb) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint; h bytea := sha256(convert_to(concat_ws('|', p_version, p_lang, p_body::text), 'UTF8'));
BEGIN
  INSERT INTO consent_text (version, lang, body, hash) VALUES (p_version, p_lang, p_body, h) ON CONFLICT (hash) DO NOTHING;
  SELECT id INTO i FROM consent_text WHERE hash = h;
  RETURN i;
END $$;

-- Which required parts are missing? Empty = the card can be handed over.
CREATE FUNCTION consent_missing(p_card bigint) RETURNS text[] LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT array_remove(ARRAY[CASE WHEN p.gdpr_required AND NOT COALESCE(a.gdpr, false) THEN 'gdpr' END,
                            CASE WHEN p.ssl_required  AND NOT COALESCE(a.ssl,  false) THEN 'ssl'  END], NULL)
    FROM consent_policy p LEFT JOIN LATERAL (SELECT gdpr, ssl FROM card_consent WHERE card_id = p_card ORDER BY id DESC LIMIT 1) a ON true;
$$;

-- For the functions below only
CREATE FUNCTION add_consent(p_card bigint, p_gdpr boolean, p_ssl boolean, p_text bigint, p_how text, p_witness bigint,
  p_by_other text DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; a card_consent;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  IF c.id IS NULL OR c.status = 'ended' THEN RAISE EXCEPTION 'The card has ended'; END IF;
  SELECT * INTO a FROM card_consent WHERE card_id = p_card ORDER BY id DESC LIMIT 1;
  INSERT INTO card_consent (card_id, gdpr, ssl, withdrawn, text_id, how, witness_id, by_other)
  VALUES (p_card, p_gdpr, p_ssl, NOT (p_gdpr OR p_ssl) AND COALESCE(a.gdpr OR a.ssl OR a.withdrawn, false), p_text, p_how, p_witness, p_by_other);
END $$;

-- The holder signed in, or the desk, where whoever is signed in becomes the witness
CREATE FUNCTION answer_consent(p_card bigint, p_gdpr boolean, p_ssl boolean, p_version text, p_lang text, p_body jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE holder bigint := (SELECT person_id FROM issued_card WHERE id = p_card); u bigint;
BEGIN
  IF me() = holder AND my_account() IS NULL THEN
    PERFORM add_consent(p_card, p_gdpr, p_ssl, keep_text(p_version, p_lang, p_body), 'signed_in', NULL);
  ELSE
    u := need_card_right('card', 'update', holder);           -- never your own card
    PERFORM add_consent(p_card, p_gdpr, p_ssl, keep_text(p_version, p_lang, p_body), 'desk', u);
  END IF;
END $$;

-- p_from is the admin's own network address. Leave it out for a mail that nobody chose the address of
CREATE FUNCTION new_consent_link(p_card bigint, p_secret_hash bytea, p_from inet DEFAULT NULL) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM need_card_right('card', 'update', (SELECT person_id FROM issued_card WHERE id = p_card));
  IF (SELECT status FROM issued_card WHERE id = p_card) = 'ended' THEN RAISE EXCEPTION 'The card has ended'; END IF;
  INSERT INTO consent_link (secret_hash, card_id, made_by, made_from)
  VALUES (p_secret_hash, p_card, CASE WHEN p_from IS NOT NULL THEN my_account() END, p_from);
  DELETE FROM consent_link WHERE card_id = p_card AND secret_hash NOT IN
    (SELECT secret_hash FROM consent_link WHERE card_id = p_card ORDER BY created_at DESC LIMIT 10);
END $$;

-- The public page. It works until the card ends, so the holder can also withdraw there. Never the name.
CREATE FUNCTION consent_by_link(p_secret_hash bytea)
RETURNS TABLE (card_no text, is_guest boolean, answered_at timestamptz, gdpr boolean, ssl boolean, withdrawn boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT c.card_no::text, c.visit_id IS NOT NULL, a.answered_at, a.gdpr, a.ssl, a.withdrawn
    FROM consent_link l JOIN issued_card c ON c.id = l.card_id AND c.status <> 'ended' AND c.valid_to > now()
    LEFT JOIN LATERAL (SELECT * FROM card_consent x WHERE x.card_id = c.id ORDER BY x.id DESC LIMIT 1) a ON true
   WHERE l.secret_hash = p_secret_hash;
$$;
-- Is somebody else than the holder using the link? 'signed_in' = whoever has it open is signed in as another person. 'address' =
-- the same network address as the admin who made it: a sign and no proof. The application writes both to the security log.
CREATE FUNCTION link_doubt(p_secret_hash bytea, p_from inet) RETURNS text LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN me() <> c.person_id THEN 'signed_in' WHEN l.made_from = p_from THEN 'address' END
    FROM consent_link l JOIN issued_card c ON c.id = l.card_id WHERE l.secret_hash = p_secret_hash;
$$;
CREATE FUNCTION answer_consent_by_link(p_secret_hash bytea, p_gdpr boolean, p_ssl boolean, p_version text, p_lang text, p_body jsonb, p_from inet)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint;
BEGIN
  SELECT c.id INTO i FROM consent_link l JOIN issued_card c ON c.id = l.card_id AND c.status <> 'ended' AND c.valid_to > now()
   WHERE l.secret_hash = p_secret_hash;
  IF i IS NULL THEN RAISE EXCEPTION 'The link does not work, or the card has ended'; END IF;
  PERFORM add_consent(i, p_gdpr, p_ssl, keep_text(p_version, p_lang, p_body), 'link', NULL, link_doubt(p_secret_hash, p_from));
END $$;

-- The rule itself. A trigger, so that no way of handing over a card can miss it.
CREATE FUNCTION check_consent() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE m text[] := consent_missing(NEW.id);
BEGIN
  IF cardinality(m) > 0 THEN RAISE EXCEPTION 'The holder has not consented to: %', array_to_string(m, ', '); END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_consent BEFORE UPDATE OF status ON issued_card FOR EACH ROW
  WHEN (NEW.status = 'active' AND OLD.status IS DISTINCT FROM 'active') EXECUTE FUNCTION check_consent();

-- Cards in use without full consent: an admin must decide what happens to them
CREATE VIEW consent_to_follow_up WITH (security_invoker = true) AS
SELECT c.id, c.card_no, c.person_id, a.answered_at, a.gdpr, a.ssl, a.withdrawn
  FROM issued_card c
  JOIN LATERAL (SELECT * FROM card_consent x WHERE x.card_id = c.id ORDER BY x.id DESC LIMIT 1) a ON NOT (a.gdpr AND a.ssl)
 WHERE c.status = 'active';

------------------------------------------------- The notice about logging, and mail
CREATE FUNCTION read_system_notice(p_version text, p_lang text, p_body jsonb) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF me() IS NULL THEN RAISE EXCEPTION 'Not allowed'; END IF;
  INSERT INTO system_notice_read (person_id, admin_account_id, text_id) VALUES (me(), my_account(), keep_text(p_version, p_lang, p_body));
END $$;

-- The outcome of a consent e-mail. The address is never saved.
ALTER TABLE mail_log DROP CONSTRAINT mail_log_kind_check,
  ADD CONSTRAINT mail_log_kind_check CHECK (kind IN ('ticket','notice','cancelled','test','consent'));
CREATE FUNCTION log_consent_mail(p_card bigint, p_status text, p_error text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card;
  PERFORM need_card_right('card', 'update', c.person_id);
  INSERT INTO mail_log (kind, location_id, own_server, status, error)
  VALUES ('consent', c.site_id, COALESCE((SELECT own FROM smtp_for(c.site_id)), false), p_status, p_error);
END $$;

------------------------------------------- UUID, date, actor and history for the settings
ALTER TABLE consent_policy
  ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  ADD created_at timestamptz NOT NULL,
  ADD created_by bigint NOT NULL REFERENCES actor(id),
  ADD updated_at timestamptz,
  ADD updated_by bigint REFERENCES actor(id),
  ADD row_version int NOT NULL;
CREATE TRIGGER trg_stamp   BEFORE INSERT OR UPDATE ON consent_policy FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_history AFTER  INSERT OR UPDATE ON consent_policy FOR EACH ROW EXECUTE FUNCTION log_change();
INSERT INTO consent_policy DEFAULT VALUES;

------------------------------------------------------------------ Row rules
ALTER TABLE consent_policy     ENABLE ROW LEVEL SECURITY;
ALTER TABLE consent_text       ENABLE ROW LEVEL SECURITY;
ALTER TABLE card_consent       ENABLE ROW LEVEL SECURITY;
ALTER TABLE consent_link       ENABLE ROW LEVEL SECURITY;      -- no policy: only the functions read it
ALTER TABLE system_notice_read ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON consent_policy     FOR SELECT TO app_user  USING (true);
CREATE POLICY p_edit ON consent_policy     FOR UPDATE TO app_admin USING (may_everywhere('admin', 'update'));
CREATE POLICY p_read ON consent_text       FOR SELECT TO app_user  USING (true);
CREATE POLICY p_read ON card_consent       FOR SELECT TO app_user  USING (EXISTS (SELECT 1 FROM issued_card c WHERE c.id = card_id));
CREATE POLICY p_read ON system_notice_read FOR SELECT TO app_user  USING (person_id = me());
REVOKE ALL ON consent_policy, consent_text, card_consent, consent_link, system_notice_read, consent_to_follow_up FROM PUBLIC;
GRANT SELECT ON consent_policy, consent_text, card_consent, system_notice_read, consent_to_follow_up TO app_user;
GRANT UPDATE (gdpr_required, ssl_required) ON consent_policy TO app_admin;

REVOKE ALL ON FUNCTION keep_text(text,text,jsonb), consent_missing(bigint), add_consent(bigint,boolean,boolean,bigint,text,bigint,text),
  answer_consent(bigint,boolean,boolean,text,text,jsonb), new_consent_link(bigint,bytea,inet), consent_by_link(bytea), link_doubt(bytea,inet),
  answer_consent_by_link(bytea,boolean,boolean,text,text,jsonb,inet), read_system_notice(text,text,jsonb), log_consent_mail(bigint,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION answer_consent(bigint,boolean,boolean,text,text,jsonb), read_system_notice(text,text,jsonb) TO app_user;
GRANT EXECUTE ON FUNCTION consent_missing(bigint), new_consent_link(bigint,bytea,inet), log_consent_mail(bigint,text,text) TO app_admin;
GRANT EXECUTE ON FUNCTION consent_by_link(bytea), link_doubt(bytea,inet), answer_consent_by_link(bytea,boolean,boolean,text,text,jsonb,inet) TO app_scan;
COMMIT;
