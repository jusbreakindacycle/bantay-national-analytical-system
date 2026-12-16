-- SCRATCH: function-boundary experiment on disposable ei02_roundtrip (synthetic data only)
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM bantay_app;
GRANT USAGE ON SCHEMA public TO bantay_app;
GRANT SELECT ON policy_decisions, audit_events, audit_chain_head TO bantay_app;

CREATE OR REPLACE FUNCTION append_event_test(p_decision_id varchar, p_decision varchar, p_actor varchar)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE s integer; prev varchar; h varchar; new_id varchar := gen_random_uuid()::text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM policy_decisions WHERE decision_id = p_decision_id) THEN
    RAISE EXCEPTION 'unknown decision';
  END IF;
  SELECT last_sequence, last_hash INTO s, prev FROM audit_chain_head WHERE id = 1 FOR UPDATE;
  s := s + 1;
  h := encode(sha256(convert_to(coalesce(prev,'') || ':' || p_decision_id || ':' || p_decision || ':' || p_actor || ':' || s::text, 'UTF8')), 'hex');
  INSERT INTO audit_events(event_id, sequence, policy_decision_id, event_type, actor_id, action, resource_id,
    matter_id, decision, reason_code, policy_version, correlation_id, occurred_at, previous_hash, event_hash)
  VALUES (new_id, s, p_decision_id, 'authorization', p_actor, 'synthetic.record.read', 'SYN-RECORD-001',
    'SYN-MATTER-001', p_decision, 'fn-test', 'v1', 'fn-test', now(), coalesce(prev,''), h);
  UPDATE audit_chain_head SET last_sequence = s, last_hash = h WHERE id = 1;
  RETURN s;
END $$;
REVOKE ALL ON FUNCTION append_event_test(varchar, varchar, varchar) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION append_event_test(varchar, varchar, varchar) TO bantay_app;

-- Owner (bantay) writes a DENY decision, as the authorization service would.
INSERT INTO policy_decisions VALUES ('dec-deny-0001','synthetic-analyst-001',NULL,'synthetic.record.read','SYN-RECORD-001','SYN-MATTER-001','SYNTHETIC_PROCUREMENT_INTEGRITY_REVIEW','SYNTHETIC_AUTHORITY_REFERENCE_ONLY',false,'deny_test','v1','corr-deny',now());
