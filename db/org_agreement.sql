-- Documentation: org_agreement.md
-- CENTRAL database: the agreement of a whole organisation on personal data and security, and optional ticks (PostgreSQL 15+)
-- Run after issuing_schedule.sql, as the owner of the tables.
--
-- An organisation (the own company or a partner) accepts once, for all its people. It is not their consent: everyone is still
-- shown the text. But the card of someone it covers does not wait for a yes to the part about personal data (gdpr). Security
-- vetting (ssl, säkerhetsskyddslagen) is never covered.
BEGIN;

------------------------------------------------------------------ The agreement
CREATE TABLE org_signer (                             -- who may sign for a partner in the customer portal
  id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id    bigint NOT NULL REFERENCES organisation(id),
  person_id bigint NOT NULL REFERENCES person(id),
  ended_at  timestamptz
);
CREATE UNIQUE INDEX ux_org_signer ON org_signer (org_id, person_id) WHERE ended_at IS NULL;

CREATE TABLE org_agreement (                          -- entries are added, never changed. The last one of each organisation counts
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  public_ref   uuid         NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  org_id       bigint       NOT NULL REFERENCES organisation(id),
  what         varchar(8)   NOT NULL CHECK (what IN ('accepted','ended')),
  at           timestamptz  NOT NULL DEFAULT now(),
  how          varchar(6)   NOT NULL CHECK (how IN ('portal','admin')),
  by_person    bigint       NOT NULL REFERENCES person(id),
  by_admin     bigint       REFERENCES admin_account(id),
  lang         char(2)      CHECK (lang IN ('sv','en')),        -- the language the representative read
  text_sv      bigint       REFERENCES consent_text(id),
  text_en      bigint       REFERENCES consent_text(id),
  rep_name_enc bytea,                                           -- the representative, encrypted by the application
  key_id       smallint,
  rep_title    varchar(100),
  reference    varchar(100),                                    -- the signed paper, when an admin enters it for a partner
  CHECK ((how = 'admin') = (by_admin IS NOT NULL)),
  CHECK (CASE what WHEN 'accepted' THEN num_nulls(lang, text_sv, text_en, rep_name_enc, key_id, rep_title) = 0
                   ELSE num_nonnulls(lang, text_sv, text_en, rep_name_enc, key_id, rep_title, reference) = 0 END)
);
CREATE INDEX ix_org_agreement ON org_agreement (org_id, id DESC);
CREATE TRIGGER trg_fixed BEFORE UPDATE OR DELETE ON org_agreement FOR EACH ROW EXECUTE FUNCTION refuse_change();

CREATE TABLE card_org (                               -- the organisation the holder belongs to. No row for a guest
  card_id      bigint PRIMARY KEY REFERENCES issued_card(id) ON DELETE CASCADE,
  org_id       bigint NOT NULL REFERENCES organisation(id),
  linked_by    bigint NOT NULL REFERENCES person(id),
  agreement_id bigint REFERENCES org_agreement(id)    -- the one that applied at the hand-over. Set by the trigger, then fixed
);

-- The agreement in force, or NULL when there is none or it has ended
CREATE FUNCTION org_agreement_now(p_org bigint) RETURNS bigint LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT id FROM (SELECT id, what FROM org_agreement WHERE org_id = p_org ORDER BY id DESC LIMIT 1) a WHERE what = 'accepted';
$$;

-- How may whoever is signed in act for the organisation? NULL = not at all
CREATE FUNCTION may_sign_for(p_org bigint) RETURNS text LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN my_account() IS NOT NULL THEN CASE WHEN may_everywhere('admin', 'update') THEN 'admin' END
              WHEN EXISTS (SELECT 1 FROM org_signer WHERE org_id = p_org AND person_id = me() AND ended_at IS NULL) THEN 'portal' END;
$$;

CREATE FUNCTION accept_org_agreement(p_org bigint, p_version text, p_lang text, p_sv jsonb, p_en jsonb, p_ref uuid,
  p_name_enc bytea, p_key_id smallint, p_title text, p_reference text DEFAULT NULL) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h text := may_sign_for(p_org); i bigint;
BEGIN
  IF h IS NULL THEN RAISE EXCEPTION 'Not allowed to sign for this organisation'; END IF;
  IF length(btrim(COALESCE(p_title, ''))) < 2 THEN RAISE EXCEPTION 'Give the title of the representative'; END IF;
  INSERT INTO org_agreement (public_ref, org_id, what, how, by_person, by_admin, lang, text_sv, text_en, rep_name_enc, key_id, rep_title, reference)
  VALUES (p_ref, p_org, 'accepted', h, me(), my_account(), p_lang, keep_text(p_version, 'sv', p_sv), keep_text(p_version, 'en', p_en),
          p_name_enc, p_key_id, btrim(p_title), NULLIF(btrim(p_reference), '')) RETURNING id INTO i;
  RETURN i;
END $$;

CREATE FUNCTION end_org_agreement(p_org bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE h text := may_sign_for(p_org);
BEGIN
  IF h IS NULL THEN RAISE EXCEPTION 'Not allowed to sign for this organisation'; END IF;
  PERFORM 1 FROM organisation WHERE id = p_org FOR UPDATE;      -- one at a time
  IF org_agreement_now(p_org) IS NULL THEN RAISE EXCEPTION 'There is no agreement to end'; END IF;
  INSERT INTO org_agreement (org_id, what, how, by_person, by_admin) VALUES (p_org, 'ended', h, me(), my_account());
END $$;

CREATE FUNCTION set_org_signer(p_org bigint, p_person bigint, p_may boolean) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF my_account() IS NULL OR NOT may_everywhere('admin', 'update') THEN RAISE EXCEPTION 'Not allowed'; END IF;
  IF p_may THEN
    INSERT INTO org_signer (org_id, person_id) VALUES (p_org, p_person) ON CONFLICT (org_id, person_id) WHERE ended_at IS NULL DO NOTHING;
  ELSE
    UPDATE org_signer SET ended_at = now() WHERE org_id = p_org AND person_id = p_person AND ended_at IS NULL;
  END IF;
END $$;

-- The base schema decides which organisation a person belongs to, so the application gives it, for every card before the
-- hand-over. Again if the person changes organisation before that.
CREATE FUNCTION set_card_org(p_card bigint, p_org bigint) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; u bigint;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  u := need_card_right('card', 'update', c.person_id);
  IF c.status IN ('active', 'ended') THEN RAISE EXCEPTION 'The card is already handed over, or has ended'; END IF;
  IF c.visit_id IS NOT NULL THEN RAISE EXCEPTION 'A guest belongs to no organisation'; END IF;
  INSERT INTO card_org (card_id, org_id, linked_by) VALUES (p_card, p_org, u)
    ON CONFLICT (card_id) DO UPDATE SET org_id = excluded.org_id, linked_by = excluded.linked_by;
END $$;

-- For the desk and for the holder: the agreement of the card's organisation. Never who signed it.
CREATE FUNCTION card_agreement(p_card bigint) RETURNS TABLE (org_id bigint, status text, at timestamptz, text_sv bigint, text_en bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT o.org_id, COALESCE(a.what, 'none'), a.at, a.text_sv, a.text_en
    FROM card_org o JOIN issued_card c ON c.id = o.card_id
    LEFT JOIN LATERAL (SELECT * FROM org_agreement x WHERE x.org_id = o.org_id ORDER BY x.id DESC LIMIT 1) a ON true
   WHERE o.card_id = p_card AND (c.person_id = me() OR may_person('card', 'read', c.person_id));
$$;

------------------------------------------------------------------ Optional ticks
CREATE TABLE card_consent_shown (                     -- the first time the holder was shown the text. An answer counts too
  card_id  bigint      PRIMARY KEY REFERENCES issued_card(id) ON DELETE CASCADE,
  shown_at timestamptz NOT NULL DEFAULT now(),
  how      varchar(9)  NOT NULL CHECK (how IN ('desk','mail','signed_in','link'))
);

-- Parts that were optional and left without a tick. The answer is still no in gdpr or ssl: this says that it is not a refusal
ALTER TABLE card_consent ADD unticked text[] NOT NULL DEFAULT '{}' CHECK (unticked <@ ARRAY['gdpr','ssl']
  AND NOT (gdpr AND 'gdpr' = ANY (unticked)) AND NOT (ssl AND 'ssl' = ANY (unticked)) AND NOT (withdrawn AND unticked <> '{}'));

-- Which parts must be a yes before the hand-over?
CREATE FUNCTION consent_required(p_card bigint) RETURNS text[] LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT array_remove(ARRAY[CASE WHEN p.gdpr_required AND org_agreement_now((SELECT org_id FROM card_org WHERE card_id = p_card)) IS NULL THEN 'gdpr' END,
                            CASE WHEN p.ssl_required THEN 'ssl' END], NULL) FROM consent_policy p;
$$;

-- Replaces the one in consent.sql. 'not_shown': nothing must be ticked, but the holder has not even been shown the text
CREATE OR REPLACE FUNCTION consent_missing(p_card bigint) RETURNS text[] LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  WITH a AS (SELECT gdpr, ssl FROM card_consent WHERE card_id = p_card ORDER BY id DESC LIMIT 1),
       m AS (SELECT COALESCE(array_agg(k), '{}') AS parts FROM unnest(consent_required(p_card)) k
              WHERE NOT COALESCE((SELECT CASE k WHEN 'gdpr' THEN gdpr ELSE ssl END FROM a), false))
  SELECT CASE WHEN parts = '{}' AND NOT EXISTS (SELECT 1 FROM a) AND NOT EXISTS (SELECT 1 FROM card_consent_shown WHERE card_id = p_card)
              THEN ARRAY['not_shown'] ELSE parts END FROM m;
$$;
CREATE OR REPLACE FUNCTION check_consent() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE m text[] := consent_missing(NEW.id);
BEGIN
  IF m = ARRAY['not_shown'] THEN RAISE EXCEPTION 'The holder has not been shown the text about personal data and security vetting'; END IF;
  IF cardinality(m) > 0 THEN RAISE EXCEPTION 'The holder has not consented to: %', array_to_string(m, ', '); END IF;
  UPDATE card_org SET agreement_id = org_agreement_now(org_id) WHERE card_id = NEW.id;
  RETURN NEW;
END $$;

-- Every answer with a yes to one part: was the other one optional, and left as it was? However the answer came.
CREATE FUNCTION note_unticked() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE need text[] := consent_required(NEW.card_id); a card_consent;
BEGIN
  IF NEW.gdpr OR NEW.ssl THEN
    SELECT * INTO a FROM card_consent WHERE card_id = NEW.card_id ORDER BY id DESC LIMIT 1;
    NEW.unticked := array_remove(ARRAY[CASE WHEN NOT (NEW.gdpr OR 'gdpr' = ANY (need) OR COALESCE(a.gdpr, false)) THEN 'gdpr' END,
                                       CASE WHEN NOT (NEW.ssl  OR 'ssl'  = ANY (need) OR COALESCE(a.ssl,  false)) THEN 'ssl'  END], NULL);
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_unticked BEFORE INSERT ON card_consent FOR EACH ROW EXECUTE FUNCTION note_unticked();

-- "I have read this", with nothing ticked. Not a refusal. Only when nothing must be ticked, and never over an earlier yes or no
CREATE FUNCTION add_consent_read(p_card bigint, p_text bigint, p_how text, p_witness bigint, p_by_other text DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c issued_card; a card_consent;
BEGIN
  SELECT * INTO c FROM issued_card WHERE id = p_card FOR UPDATE;
  IF c.id IS NULL OR c.status = 'ended' THEN RAISE EXCEPTION 'The card has ended'; END IF;
  SELECT * INTO a FROM card_consent WHERE card_id = p_card ORDER BY id DESC LIMIT 1;
  IF consent_required(p_card) <> '{}' OR (a.id IS NOT NULL AND a.unticked <> '{gdpr,ssl}') THEN RAISE EXCEPTION 'Say yes or no to the consent'; END IF;
  INSERT INTO card_consent (card_id, gdpr, ssl, withdrawn, text_id, how, witness_id, by_other, unticked)
  VALUES (p_card, false, false, false, p_text, p_how, p_witness, p_by_other, '{gdpr,ssl}');
END $$;
CREATE FUNCTION read_consent(p_card bigint, p_version text, p_lang text, p_body jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE holder bigint := (SELECT person_id FROM issued_card WHERE id = p_card); u bigint;
BEGIN
  IF me() = holder AND my_account() IS NULL THEN
    PERFORM add_consent_read(p_card, keep_text(p_version, p_lang, p_body), 'signed_in', NULL);
  ELSE
    u := need_card_right('card', 'update', holder);           -- never your own card
    PERFORM add_consent_read(p_card, keep_text(p_version, p_lang, p_body), 'desk', u);
  END IF;
END $$;
CREATE FUNCTION read_consent_by_link(p_secret_hash bytea, p_version text, p_lang text, p_body jsonb, p_from inet) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE i bigint;
BEGIN
  SELECT c.id INTO i FROM consent_link l JOIN issued_card c ON c.id = l.card_id AND c.status <> 'ended' AND c.valid_to > now()
   WHERE l.secret_hash = p_secret_hash;
  IF i IS NULL THEN RAISE EXCEPTION 'The link does not work, or the card has ended'; END IF;
  PERFORM add_consent_read(i, keep_text(p_version, p_lang, p_body), 'link', NULL, link_doubt(p_secret_hash, p_from));
END $$;

-- The holder has opened the text, or the desk has turned the screen to them (p_mailed: the mail has been sent)
CREATE FUNCTION note_consent_shown(p_card bigint, p_mailed boolean DEFAULT false) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE holder bigint := (SELECT person_id FROM issued_card WHERE id = p_card); own boolean := me() = holder AND my_account() IS NULL;
BEGIN
  IF own IS NOT TRUE THEN PERFORM need_card_right('card', 'update', holder); END IF;
  INSERT INTO card_consent_shown (card_id, how) VALUES (p_card, CASE WHEN own THEN 'signed_in' WHEN p_mailed THEN 'mail' ELSE 'desk' END)
    ON CONFLICT DO NOTHING;
END $$;
-- The public page has shown the text. Not counted when it may be the admin who made the link, see link_doubt()
CREATE FUNCTION note_consent_shown_by_link(p_secret_hash bytea, p_from inet) RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = public, pg_temp AS $$
  INSERT INTO card_consent_shown (card_id, how)
  SELECT c.id, 'link' FROM consent_link l JOIN issued_card c ON c.id = l.card_id AND c.status <> 'ended' AND c.valid_to > now()
   WHERE l.secret_hash = p_secret_hash AND link_doubt(p_secret_hash, p_from) IS NULL ON CONFLICT DO NOTHING;
$$;

-- An optional part that was only left without a tick is nothing to follow up
CREATE OR REPLACE VIEW consent_to_follow_up WITH (security_invoker = true) AS
SELECT c.id, c.card_no, c.person_id, a.answered_at, a.gdpr, a.ssl, a.withdrawn
  FROM issued_card c
  JOIN LATERAL (SELECT * FROM card_consent x WHERE x.card_id = c.id ORDER BY x.id DESC LIMIT 1) a
    ON NOT ((a.gdpr OR 'gdpr' = ANY (a.unticked)) AND (a.ssl OR 'ssl' = ANY (a.unticked)))
 WHERE c.status = 'active';

------------------------------------------- UUID, date, actor and history for the signers
ALTER TABLE org_signer
  ADD public_ref uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  ADD created_at timestamptz NOT NULL,
  ADD created_by bigint NOT NULL REFERENCES actor(id),
  ADD updated_at timestamptz,
  ADD updated_by bigint REFERENCES actor(id),
  ADD row_version int NOT NULL;
CREATE TRIGGER trg_stamp   BEFORE INSERT OR UPDATE ON org_signer FOR EACH ROW EXECUTE FUNCTION stamp_row();
CREATE TRIGGER trg_history AFTER  INSERT OR UPDATE ON org_signer FOR EACH ROW EXECUTE FUNCTION log_change();

------------------------------------------------------------------ Row rules
ALTER TABLE org_signer         ENABLE ROW LEVEL SECURITY;
ALTER TABLE org_agreement      ENABLE ROW LEVEL SECURITY;
ALTER TABLE card_org           ENABLE ROW LEVEL SECURITY;
ALTER TABLE card_consent_shown ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON org_signer         FOR SELECT TO app_user USING (person_id = me() OR may_everywhere('admin', 'update'));
CREATE POLICY p_read ON org_agreement      FOR SELECT TO app_user USING (may_sign_for(org_id) IS NOT NULL);     -- with the representative's name
CREATE POLICY p_read ON card_org           FOR SELECT TO app_user USING (EXISTS (SELECT 1 FROM issued_card c WHERE c.id = card_id));
CREATE POLICY p_read ON card_consent_shown FOR SELECT TO app_user USING (EXISTS (SELECT 1 FROM issued_card c WHERE c.id = card_id));
REVOKE ALL ON org_signer, org_agreement, card_org, card_consent_shown FROM PUBLIC;
GRANT SELECT ON org_signer, org_agreement, card_org, card_consent_shown TO app_user;             -- written only by the functions

REVOKE ALL ON FUNCTION org_agreement_now(bigint), may_sign_for(bigint), end_org_agreement(bigint), set_org_signer(bigint,bigint,boolean),
  accept_org_agreement(bigint,text,text,jsonb,jsonb,uuid,bytea,smallint,text,text), set_card_org(bigint,bigint), card_agreement(bigint),
  consent_required(bigint), note_unticked(), add_consent_read(bigint,bigint,text,bigint,text), read_consent(bigint,text,text,jsonb),
  read_consent_by_link(bytea,text,text,jsonb,inet), note_consent_shown(bigint,boolean), note_consent_shown_by_link(bytea,inet) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION may_sign_for(bigint), end_org_agreement(bigint), card_agreement(bigint), consent_required(bigint),
  accept_org_agreement(bigint,text,text,jsonb,jsonb,uuid,bytea,smallint,text,text), read_consent(bigint,text,text,jsonb),
  note_consent_shown(bigint,boolean) TO app_user;
GRANT EXECUTE ON FUNCTION set_org_signer(bigint,bigint,boolean), set_card_org(bigint,bigint) TO app_admin;
GRANT EXECUTE ON FUNCTION consent_required(bigint), read_consent_by_link(bytea,text,text,jsonb,inet), note_consent_shown_by_link(bytea,inet) TO app_scan;
COMMIT;
