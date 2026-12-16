-- SCRATCH DRY RUN of the proposed privilege model (design validation only, not the repository migration).
-- Scratch role names: priv_owner (NOLOGIN owner), priv_migrator (LOGIN, member of owner; migrations only),
-- priv_runtime (LOGIN, application), priv_verifier (LOGIN, read-only audit verification).
-- roles
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='priv_owner') THEN CREATE ROLE priv_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='priv_migrator') THEN CREATE ROLE priv_migrator LOGIN PASSWORD '<REDACTED>' NOSUPERUSER NOCREATEDB NOCREATEROLE; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='priv_runtime') THEN CREATE ROLE priv_runtime LOGIN PASSWORD '<REDACTED>' NOSUPERUSER NOCREATEDB NOCREATEROLE; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='priv_verifier') THEN CREATE ROLE priv_verifier LOGIN PASSWORD '<REDACTED>' NOSUPERUSER NOCREATEDB NOCREATEROLE; END IF;
END $$;
GRANT priv_owner TO priv_migrator;
-- schema: owned by priv_owner, no CREATE for anyone but owner
ALTER SCHEMA public OWNER TO priv_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
-- objects are created by migrator via SET ROLE priv_owner (simulated here by creating as priv_owner)
SET ROLE priv_owner;
CREATE TABLE policy_decisions (decision_id varchar PRIMARY KEY, actor_id varchar NOT NULL, actor_role varchar, action varchar NOT NULL, resource_id varchar NOT NULL, matter_id varchar NOT NULL, purpose_code varchar NOT NULL, legal_basis_reference varchar NOT NULL, allowed boolean NOT NULL, reason_code varchar NOT NULL, policy_version varchar NOT NULL, correlation_id varchar NOT NULL, decided_at timestamptz NOT NULL);
CREATE TABLE audit_chain_head (id integer PRIMARY KEY, last_sequence integer NOT NULL, last_hash varchar NOT NULL);
INSERT INTO audit_chain_head VALUES (1, 0, 'GENESIS');
CREATE TABLE audit_events (event_id varchar PRIMARY KEY, sequence integer NOT NULL UNIQUE, policy_decision_id varchar NOT NULL REFERENCES policy_decisions(decision_id), event_type varchar NOT NULL, actor_id varchar NOT NULL, action varchar NOT NULL, resource_id varchar NOT NULL, matter_id varchar NOT NULL, decision varchar NOT NULL, reason_code varchar NOT NULL, policy_version varchar NOT NULL, correlation_id varchar NOT NULL, occurred_at timestamptz NOT NULL, previous_hash varchar NOT NULL, event_hash varchar NOT NULL);
CREATE OR REPLACE FUNCTION reject_audit_mutation() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'append-only: % denied on %', TG_OP, TG_TABLE_NAME; END $$;
CREATE TRIGGER policy_decisions_no_mutation BEFORE UPDATE OR DELETE ON policy_decisions FOR EACH ROW EXECUTE FUNCTION reject_audit_mutation();
CREATE TRIGGER audit_events_no_mutation BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION reject_audit_mutation();
CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_mutation();
CREATE TRIGGER policy_decisions_no_truncate BEFORE TRUNCATE ON policy_decisions FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_mutation();
-- append function: the only write path for audit events. SECURITY DEFINER, owned by priv_owner, fixed search_path.
CREATE OR REPLACE FUNCTION audit_append_event(p_decision_id varchar, p_decision varchar, p_actor varchar)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE s integer; prev varchar; h varchar;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM policy_decisions WHERE decision_id = p_decision_id) THEN RAISE EXCEPTION 'unknown decision'; END IF;
  SELECT last_sequence, last_hash INTO s, prev FROM audit_chain_head WHERE id = 1 FOR UPDATE;
  s := s + 1;
  h := encode(sha256(convert_to(prev || ':' || p_decision_id || ':' || p_decision || ':' || p_actor || ':' || s::text, 'UTF8')), 'hex');
  INSERT INTO audit_events VALUES (gen_random_uuid()::text, s, p_decision_id, 'authorization', p_actor, 'synthetic.record.read', 'SYN-RECORD-001', 'SYN-MATTER-001', p_decision, 'fn', 'v1', 'dry-run', now(), prev, h);
  UPDATE audit_chain_head SET last_sequence = s, last_hash = h WHERE id = 1;
  RETURN s;
END $$;
-- decision writer: the only write path for policy decisions (same pattern)
CREATE OR REPLACE FUNCTION policy_decision_record(p_decision_id varchar, p_actor varchar, p_allowed boolean)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  INSERT INTO policy_decisions VALUES (p_decision_id, p_actor, NULL, 'synthetic.record.read', 'SYN-RECORD-001', 'SYN-MATTER-001', 'SYNTHETIC_PROCUREMENT_INTEGRITY_REVIEW', 'SYNTHETIC_AUTHORITY_REFERENCE_ONLY', p_allowed, 'dry', 'v1', 'dry-run', now());
$$;
RESET ROLE;
-- ===== GRANT / REVOKE matrix (proposed) =====
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, priv_runtime, priv_verifier;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON audit_chain_head FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO priv_runtime, priv_verifier;
GRANT SELECT ON policy_decisions, audit_events, audit_chain_head TO priv_verifier;
GRANT SELECT ON policy_decisions, audit_events TO priv_runtime;
GRANT EXECUTE ON FUNCTION audit_append_event(varchar, varchar, varchar) TO priv_runtime;
GRANT EXECUTE ON FUNCTION policy_decision_record(varchar, varchar, boolean) TO priv_runtime;
-- Revoke the default EXECUTE that PUBLIC receives on functions
REVOKE EXECUTE ON FUNCTION audit_append_event(varchar, varchar, varchar) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION policy_decision_record(varchar, varchar, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION audit_append_event(varchar, varchar, varchar) TO priv_runtime;
GRANT EXECUTE ON FUNCTION policy_decision_record(varchar, varchar, boolean) TO priv_runtime;
