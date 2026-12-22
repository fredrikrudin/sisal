-- Documentation: roles_approval_cost.md
-- Role hierarchy, conflicts, step approval and cost centers (PostgreSQL 13+)
-- Run after service_layer.sql.
BEGIN;

---------------------------------------------------------------- Cost centers
CREATE TABLE cost_center (
  id        bigint PRIMARY KEY,
  code      varchar(20)  NOT NULL UNIQUE,
  name      varchar(100) NOT NULL,
  parent_id bigint       REFERENCES cost_center(id),
  owner_id  bigint       NOT NULL REFERENCES person(id),
  status    smallint     NOT NULL DEFAULT 1,
  CHECK (parent_id <> id)
);
ALTER TABLE employment          ADD cost_center_id bigint REFERENCES cost_center(id);
ALTER TABLE external_assignment ADD cost_center_id bigint REFERENCES cost_center(id);
ALTER TABLE service_role        ADD monthly_cost numeric(12,2) NOT NULL DEFAULT 0 CHECK (monthly_cost >= 0);

------------------------------------------------- Role hierarchy and conflicts
CREATE TABLE role_inclusion (          -- e.g. administrator includes user
  role_id     bigint NOT NULL REFERENCES service_role(id),
  includes_id bigint NOT NULL REFERENCES service_role(id),
  PRIMARY KEY (role_id, includes_id)
);

CREATE FUNCTION effective_roles(p_role bigint) RETURNS SETOF bigint
LANGUAGE sql STABLE AS $$
  WITH RECURSIVE r(id) AS (
    SELECT p_role UNION
    SELECT i.includes_id FROM role_inclusion i JOIN r ON r.id = i.role_id)
  SELECT id FROM r;
$$;

CREATE TABLE role_conflict (
  id       bigint PRIMARY KEY,
  role_a   bigint       NOT NULL REFERENCES service_role(id),
  role_b   bigint       NOT NULL REFERENCES service_role(id),
  severity varchar(9)   NOT NULL CHECK (severity IN ('block','exception')),
  reason   varchar(200) NOT NULL,
  UNIQUE (role_a, role_b),
  CHECK (role_a < role_b)              -- each pair is stored once
);

CREATE TABLE conflict_exception (
  id            bigint PRIMARY KEY,
  conflict_id   bigint       NOT NULL REFERENCES role_conflict(id),
  person_id     bigint       NOT NULL REFERENCES person(id),
  extra_control varchar(200) NOT NULL, -- e.g. monthly review
  approved_by   bigint       NOT NULL REFERENCES person(id),
  valid_from    timestamptz  NOT NULL,
  valid_to      timestamptz  NOT NULL,
  revoked_at    timestamptz,
  CHECK (approved_by <> person_id),
  CHECK (valid_to > valid_from)
);

-- Conflicts between two roles, including everything they inherit
CREATE FUNCTION conflicts_between(p_a bigint, p_b bigint) RETURNS SETOF role_conflict
LANGUAGE sql STABLE AS $$
  SELECT c.* FROM role_conflict c
   WHERE (c.role_a IN (SELECT effective_roles(p_a)) AND c.role_b IN (SELECT effective_roles(p_b)))
      OR (c.role_a IN (SELECT effective_roles(p_b)) AND c.role_b IN (SELECT effective_roles(p_a)));
$$;

CREATE FUNCTION check_inclusion() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  LOCK TABLE role_inclusion IN SHARE ROW EXCLUSIVE MODE;
  IF NEW.role_id IN (SELECT effective_roles(NEW.includes_id)) THEN
    RAISE EXCEPTION 'Roles cannot include each other in a circle';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE ON role_inclusion
  FOR EACH ROW EXECUTE FUNCTION check_inclusion();

CREATE FUNCTION check_role_conflict() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE c record;
BEGIN
  IF NEW.revoked_at IS NOT NULL THEN RETURN NEW; END IF;   -- revoking is always allowed
  PERFORM 1 FROM person WHERE id = NEW.person_id FOR UPDATE; -- one grant at a time per person
  FOR c IN
    SELECT x.* FROM (
      SELECT NEW.role_id AS role_id                          -- conflict inside the role itself
      UNION
      SELECT sa.role_id FROM service_access sa
       WHERE sa.person_id = NEW.person_id AND sa.revoked_at IS NULL
         AND sa.valid_from < NEW.valid_to AND sa.valid_to > NEW.valid_from
    ) held CROSS JOIN LATERAL conflicts_between(NEW.role_id, held.role_id) x
  LOOP
    IF c.severity = 'block' THEN
      RAISE EXCEPTION 'Conflicting roles: %', c.reason;
    ELSIF NOT EXISTS (
      SELECT 1 FROM conflict_exception e
       WHERE e.conflict_id = c.id AND e.person_id = NEW.person_id AND e.revoked_at IS NULL
         AND e.valid_from <= NEW.valid_from AND e.valid_to >= NEW.valid_to) THEN
      RAISE EXCEPTION 'Conflicting roles need an exception: %', c.reason;
    END IF;
  END LOOP;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_conflict BEFORE INSERT OR UPDATE ON service_access
  FOR EACH ROW EXECUTE FUNCTION check_role_conflict();

-- Finds conflicts that appeared later, e.g. when a new conflict rule was added
CREATE VIEW current_conflicts AS
SELECT DISTINCT a.person_id, c.id AS conflict_id, c.severity, c.reason
  FROM service_access a
  JOIN service_access b ON b.person_id = a.person_id AND b.role_id >= a.role_id
  CROSS JOIN LATERAL conflicts_between(a.role_id, b.role_id) c
 WHERE a.revoked_at IS NULL AND now() >= a.valid_from AND now() < a.valid_to
   AND b.revoked_at IS NULL AND now() >= b.valid_from AND now() < b.valid_to;

------------------------------------------------------------- Step approval
CREATE TABLE approval_step (
  rule_id          bigint      NOT NULL REFERENCES approval_rule(id),
  step_no          smallint    NOT NULL CHECK (step_no > 0),
  approver_kind    varchar(13) NOT NULL
                   CHECK (approver_kind IN ('supervisor','service_owner','cost_owner','role')),
  approver_role_id bigint      REFERENCES service_role(id),   -- only for kind 'role'
  PRIMARY KEY (rule_id, step_no),
  CHECK ((approver_kind = 'role') = (approver_role_id IS NOT NULL))
);

CREATE TABLE approval_delegate (       -- stand-in during holiday or illness
  person_id   bigint      NOT NULL REFERENCES person(id),
  delegate_id bigint      NOT NULL REFERENCES person(id),
  valid_from  timestamptz NOT NULL,
  valid_to    timestamptz NOT NULL,
  PRIMARY KEY (person_id, delegate_id, valid_from),
  CHECK (person_id <> delegate_id),
  CHECK (valid_to > valid_from)
);

ALTER TABLE approval_rule     ALTER approver_role DROP NOT NULL;
ALTER TABLE approval_request  ADD cost_center_id bigint REFERENCES cost_center(id);
ALTER TABLE approval_decision ADD step_no smallint NOT NULL DEFAULT 1;
ALTER TABLE service_access    ADD request_id     bigint UNIQUE REFERENCES approval_request(id),
                              ADD cost_center_id bigint REFERENCES cost_center(id);

-- Employees: their manager. Externals: their sponsor.
CREATE FUNCTION supervisor_of(p_person bigint) RETURNS bigint LANGUAGE sql STABLE AS $$
  SELECT COALESCE(
    (SELECT manager_id FROM employment
      WHERE person_id = p_person AND valid_from <= current_date
        AND (valid_to IS NULL OR valid_to >= current_date)
      ORDER BY valid_from DESC LIMIT 1),
    (SELECT sponsor_id FROM external_assignment
      WHERE person_id = p_person AND status = 1
        AND valid_from <= now() AND valid_to > now()
      ORDER BY valid_from DESC LIMIT 1));
$$;

-- decision: 1 = approve, 2 = deny.  request status: 1 pending, 2 approved, 3 denied, 4 used
CREATE FUNCTION check_decision() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE q approval_request; s approval_step; expected bigint; next_step smallint; me bigint;
BEGIN
  IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Decisions cannot be changed'; END IF;
  SELECT * INTO q FROM approval_request WHERE id = NEW.request_id FOR UPDATE;
  IF NOT EXISTS (SELECT 1 FROM approval_step WHERE rule_id = q.rule_id) THEN RETURN NEW; END IF;

  IF q.status <> 1 OR now() >= q.valid_to THEN RAISE EXCEPTION 'The request is no longer open'; END IF;
  SELECT person_id INTO me FROM actor WHERE id = current_setting('app.actor_id')::bigint;
  IF me IS DISTINCT FROM NEW.approver_id THEN RAISE EXCEPTION 'You can only decide as yourself'; END IF;
  IF NEW.approver_id = q.person_id THEN RAISE EXCEPTION 'Nobody can approve their own request'; END IF;

  SELECT min(step_no) INTO next_step FROM approval_step st
   WHERE st.rule_id = q.rule_id AND NOT EXISTS (
     SELECT 1 FROM approval_decision d WHERE d.request_id = q.id AND d.step_no = st.step_no);
  IF NEW.step_no IS DISTINCT FROM next_step THEN RAISE EXCEPTION 'Step % is next', next_step; END IF;
  SELECT * INTO s FROM approval_step WHERE rule_id = q.rule_id AND step_no = NEW.step_no;

  IF s.approver_kind = 'role' THEN
    IF NOT EXISTS (SELECT 1 FROM service_access sa
        WHERE sa.person_id = NEW.approver_id AND sa.revoked_at IS NULL
          AND now() >= sa.valid_from AND now() < sa.valid_to
          AND s.approver_role_id IN (SELECT effective_roles(sa.role_id))) THEN
      RAISE EXCEPTION 'The approver does not have the required role';
    END IF;
  ELSE
    expected := CASE s.approver_kind
      WHEN 'supervisor'    THEN supervisor_of(q.person_id)
      WHEN 'cost_owner'    THEN (SELECT owner_id FROM cost_center WHERE id = q.cost_center_id)
      WHEN 'service_owner' THEN (SELECT sv.owner_id FROM approval_rule ru
                                   JOIN service_role r ON r.id = ru.service_role_id
                                   JOIN service sv     ON sv.id = r.service_id
                                  WHERE ru.id = q.rule_id) END;
    IF expected IS NULL THEN RAISE EXCEPTION 'No % is registered', s.approver_kind; END IF;
    IF NEW.approver_id <> expected AND NOT EXISTS (
        SELECT 1 FROM approval_delegate g
         WHERE g.person_id = expected AND g.delegate_id = NEW.approver_id
           AND now() >= g.valid_from AND now() < g.valid_to) THEN
      RAISE EXCEPTION 'Only the % or their stand-in can decide this step', s.approver_kind;
    END IF;
  END IF;

  IF NEW.decision <> 1 THEN
    UPDATE approval_request SET status = 3 WHERE id = q.id;
  ELSIF NEW.step_no = (SELECT max(step_no) FROM approval_step WHERE rule_id = q.rule_id) THEN
    UPDATE approval_request SET status = 2 WHERE id = q.id;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_check BEFORE INSERT OR UPDATE OR DELETE ON approval_decision
  FOR EACH ROW EXECUTE FUNCTION check_decision();

-- A role with approval steps can only be granted from an approved request
CREATE FUNCTION check_request() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE q approval_request;
BEGIN
  IF EXISTS (SELECT 1 FROM approval_rule ru JOIN approval_step st ON st.rule_id = ru.id
              WHERE ru.service_role_id = NEW.role_id) THEN
    SELECT r.* INTO q FROM approval_request r JOIN approval_rule ru ON ru.id = r.rule_id
     WHERE r.id = NEW.request_id AND r.person_id = NEW.person_id
       AND ru.service_role_id = NEW.role_id AND r.status = 2 AND now() < r.valid_to
       FOR UPDATE OF r;
    IF NOT FOUND THEN RAISE EXCEPTION 'An approved request is required for this role'; END IF;
    NEW.cost_center_id := COALESCE(q.cost_center_id, NEW.cost_center_id);
    UPDATE approval_request SET status = 4 WHERE id = q.id;   -- works once
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_request BEFORE INSERT ON service_access
  FOR EACH ROW EXECUTE FUNCTION check_request();

-- Person, role and request may not be swapped, or the date extended, after approval
CREATE FUNCTION protect_grant() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.person_id, NEW.role_id, NEW.valid_from) IS DISTINCT FROM (OLD.person_id, OLD.role_id, OLD.valid_from)
     OR NEW.request_id IS DISTINCT FROM OLD.request_id
     OR NEW.valid_to > OLD.valid_to
     OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NULL) THEN
    RAISE EXCEPTION 'A grant can only be shortened or revoked; make a new request instead';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_protect BEFORE UPDATE ON service_access
  FOR EACH ROW EXECUTE FUNCTION protect_grant();

---------------------------------------------------------------- Cost report
CREATE VIEW monthly_cost_per_center AS
SELECT cc.code, cc.name, s.name AS service, count(*) AS grants, sum(r.monthly_cost) AS monthly_cost
  FROM service_access sa
  JOIN service_role r ON r.id = sa.role_id
  JOIN service s      ON s.id = r.service_id
  LEFT JOIN cost_center cc ON cc.id = sa.cost_center_id
 WHERE sa.revoked_at IS NULL AND now() >= sa.valid_from AND now() < sa.valid_to
 GROUP BY cc.code, cc.name, s.name;

-------------------------------- Same UUID, date, actor and history columns
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['cost_center','role_inclusion','role_conflict',
                           'conflict_exception','approval_step','approval_delegate'] LOOP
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

COMMIT;
