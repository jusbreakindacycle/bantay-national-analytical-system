"""SCRATCH: omission / insertion / modification scenarios against copies of a baseline. Synthetic data only."""
import json, os, sys, uuid
from datetime import UTC, datetime
import psycopg
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from bantay.database import build_engine
from bantay.audit import ledger
from bantay.audit.ledger import append_authorization_event
from bantay.models import AuditEvent, AuditChainHead, PolicyDecision

S = os.environ["SCRATCH"]; HOST = "127.0.0.1:5432"
RECEIPTS = json.load(open(f"{S}/completeness/receipts.json"))
CKPT = json.load(open(f"{S}/completeness/checkpoint_seq7.json"))
receipt_ids = {r["decision_id"] for r in RECEIPTS}

def admin_conn(db):  # superuser, replication-role trigger bypass
    c = psycopg.connect(f"postgresql://postgres@{HOST}/{db}", autocommit=True)
    c.execute("SET session_replication_role = replica")
    return c

def create_copy(name):
    p = psycopg.connect(f"postgresql://postgres@{HOST}/postgres", autocommit=True)
    p.execute(f'DROP DATABASE IF EXISTS "{name}"'); p.execute(f'CREATE DATABASE "{name}" TEMPLATE completeness_base OWNER bantay'); p.close()

def app_engine(db):
    return build_engine(f"postgresql+psycopg://bantay:<REDACTED>@{HOST}/{db}")

def check(db):
    eng = app_engine(db)
    with Session(eng) as s:
        internal = ledger.verify_audit_chain(s)
        ev7 = s.scalar(select(AuditEvent).where(AuditEvent.sequence == 7))
        ck_ok = ev7 is not None and ev7.event_hash == CKPT["head_hash_at_7"]
        events = s.scalars(select(AuditEvent)).all()
        ev_decisions = {e.policy_decision_id for e in events}
    eng.dispose()
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(CKPT["public_key"])).verify(
            bytes.fromhex(CKPT["signature"]), json.dumps({"checkpoint_seq": 7, "head_hash_at_7": CKPT["head_hash_at_7"]}, sort_keys=True, separators=(",", ":")).encode())
        sig_ok = True
    except InvalidSignature:
        sig_ok = False
    missing = sorted(receipt_ids - ev_decisions); extra = sorted(ev_decisions - receipt_ids)
    return {"internal_verify": internal, "checkpoint_seq7_matches": ck_ok and sig_ok,
            "receipts_missing_from_db": len(missing), "events_without_receipt": len(extra), "events": len(events)}

def rehash_from(conn, from_seq):
    rows = conn.execute("SELECT sequence, policy_decision_id, event_type, actor_id, action, resource_id, matter_id, decision, reason_code, policy_version, correlation_id, occurred_at, previous_hash, event_hash FROM audit_events ORDER BY sequence").fetchall()
    prev = None
    for r in rows:
        seq = r[0]
        if prev is None:
            prev = conn.execute("SELECT event_hash FROM audit_events WHERE sequence = %s", (from_seq - 1,)).fetchone()
            prev = prev[0] if prev else ledger.GENESIS_HASH
        if seq >= from_seq:
            payload = ledger._payload(sequence=seq, policy_decision_id=r[1], event_type=r[2], actor_id=r[3], action=r[4], resource_id=r[5],
                                      matter_id=r[6], decision=r[7], reason_code=r[8], policy_version=r[9], correlation_id=r[10], occurred_at=r[11])
            h = ledger._digest(prev, payload)
            conn.execute("UPDATE audit_events SET previous_hash=%s, event_hash=%s WHERE sequence=%s", (prev, h, seq))
            prev = h
        else:
            prev = r[13]
    last = conn.execute("SELECT max(sequence), (SELECT event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1) FROM audit_events").fetchone()
    conn.execute("UPDATE audit_chain_head SET last_sequence=%s, last_hash=%s WHERE id=1", (last[0], last[1]))

def insert_decision(conn, did):
    conn.execute("INSERT INTO policy_decisions (decision_id, actor_id, actor_role, action, resource_id, matter_id, purpose_code, legal_basis_reference, allowed, reason_code, policy_version, correlation_id, decided_at) VALUES (%s,'synthetic-analyst-001','analyst','synthetic.record.read','SYN-RECORD-001','SYN-MATTER-001','SYNTHETIC_PROCUREMENT_INTEGRITY_REVIEW','SYNTHETIC_AUTHORITY_REFERENCE_ONLY',true,'allowed','v1','forged',now())", (did,))

results = {}
def scenario(key, desc, mutate):
    db = f"sc_{key}"; create_copy(db); CURRENT_DB["name"] = db; c = admin_conn(db); mutate(c); c.close()
    results[key] = {"attack": desc, **check(db)}
    print(key, json.dumps(results[key]))

def s_c1(c): c.execute("UPDATE audit_events SET reason_code='tampered' WHERE sequence=5")
def s_c2(c): c.execute("DELETE FROM audit_events WHERE sequence=5")
def s_c3(c):
    c.execute("DELETE FROM audit_events WHERE sequence=10")
    c.execute("UPDATE audit_chain_head SET last_sequence=9, last_hash=(SELECT event_hash FROM audit_events WHERE sequence=9) WHERE id=1")
def s_c4(c):
    c.execute("UPDATE audit_events SET sequence=-3 WHERE sequence=3"); c.execute("UPDATE audit_events SET sequence=3 WHERE sequence=4"); c.execute("UPDATE audit_events SET sequence=4 WHERE sequence=-3")
def s_c5(c):  # fabricated event through the REAL ledger code, as superuser, for a decision not in the receipts
    did = str(uuid.uuid4()); insert_decision(c, did)
    with Session(app_engine_for_admin()) as s:
        append_authorization_event(s, policy_decision_id=did, actor_id="synthetic-analyst-001", action="synthetic.record.read",
            resource_id="SYN-RECORD-001", matter_id="SYN-MATTER-001", decision="allow", reason_code="forged", policy_version="v1", correlation_id="forged")
        s.commit()
CURRENT_DB = {"name": None}
def app_engine_for_admin():
    return build_engine(f"postgresql+psycopg://postgres@{HOST}/{CURRENT_DB['name']}")
def s_c6(c):  # rewrite event 5 and rebuild the suffix so the internal chain is consistent
    c.execute("UPDATE audit_events SET reason_code='rewritten' WHERE sequence=5"); rehash_from(c, 5)
def s_c7(c):  # omit 8-10 after checkpoint 7 and reset head to 7 (consistent prefix)
    c.execute("DELETE FROM audit_events WHERE sequence >= 8")
    c.execute("UPDATE audit_chain_head SET last_sequence=7, last_hash=(SELECT event_hash FROM audit_events WHERE sequence=7) WHERE id=1")
def s_c8(c):  # delete last event but leave head unchanged
    c.execute("DELETE FROM audit_events WHERE sequence=10")
def s_c9(c):  # raw SQL insert with a made-up hash
    c.execute("INSERT INTO audit_events (event_id,sequence,policy_decision_id,event_type,actor_id,action,resource_id,matter_id,decision,reason_code,policy_version,correlation_id,occurred_at,previous_hash,event_hash) SELECT gen_random_uuid()::text, 11, policy_decision_id, event_type, actor_id, action, resource_id, matter_id, 'allow', 'raw', policy_version, 'raw', now(), event_hash, 'deadbeef' FROM audit_events WHERE sequence=10")
    c.execute("UPDATE audit_chain_head SET last_sequence=11, last_hash='deadbeef' WHERE id=1")
def s_c10(c):  # no-op control: baseline must show clean results
    pass

scenario("C00", "control: untouched baseline", s_c10)
scenario("C01", "modify event 5 content, no rehash", s_c1)
scenario("C02", "delete middle event 5, head unchanged", s_c2)
scenario("C03", "delete last event 10 and reset head to 9", s_c3)
scenario("C04", "swap sequences 3 and 4 (no rehash)", s_c4)
scenario("C05", "fabricated event via real ledger code, valid chain, no matching receipt", s_c5)
scenario("C06", "rewrite event 5 and rebuild suffix and head (consistent chain)", s_c6)
scenario("C07", "omit events 8-10 after checkpoint 7, reset head to 7", s_c7)
scenario("C08", "delete last event 10, head left at 10", s_c8)
scenario("C09", "raw INSERT of event 11 with made-up hash, head updated", s_c9)
json.dump(results, open(f"{S}/completeness/scenario_results.json", "w"), indent=1, default=str)
print("written")
