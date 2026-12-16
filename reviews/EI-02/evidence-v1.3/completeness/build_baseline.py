"""SCRATCH: build a baseline with 10 real events via the candidate service; keep an independent receipt log and a signed checkpoint at event 7."""
import json, os
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select, func
from bantay.database import build_engine, build_session_factory
from bantay.authorization.service import authorize_and_record
from bantay.models import AuditEvent, AuditChainHead
from bantay.synthetic.seed import PURPOSE, LEGAL_BASIS
from bantay.audit import ledger
S = os.environ["SCRATCH"]
engine = build_engine(os.environ["DATABASE_URL"]); F = build_session_factory(engine)
receipts = []  # independent collector: receipt written at the API boundary, outside the database
for i in range(10):
    actor = "synthetic-analyst-001" if i % 3 else "synthetic-analyst-002"   # 002 is not assigned -> deny
    with F() as s:
        did, res = authorize_and_record(s, environment="synthetic", actor_id=actor, matter_id="SYN-MATTER-001",
            resource_id="SYN-RECORD-001", purpose_code=PURPOSE, legal_basis_reference=LEGAL_BASIS, correlation_id=f"base-{i}")
    receipts.append({"decision_id": did, "actor_id": actor, "decision": res.decision})
with F() as s:
    head = s.get(AuditChainHead, 1)
    seq7 = s.scalar(select(AuditEvent).where(AuditEvent.sequence == 7))
    checkpoint = {"checkpoint_seq": 7, "head_hash_at_7": seq7.event_hash}
ckey = Ed25519PrivateKey.generate()  # signer key held outside the database in the design; generated here for the experiment
body = json.dumps(checkpoint, sort_keys=True, separators=(",", ":")).encode()
checkpoint["signature"] = ckey.sign(body).hex()
checkpoint["public_key"] = ckey.public_key().public_bytes_raw().hex()
json.dump(receipts, open(f"{S}/completeness/receipts.json", "w"), indent=1)
json.dump(checkpoint, open(f"{S}/completeness/checkpoint_seq7.json", "w"), indent=1)
with F() as s:
    print("events:", s.scalar(select(func.count()).select_from(AuditEvent)), "| head seq:", s.get(AuditChainHead,1).last_sequence,
          "| verify:", ledger.verify_audit_chain(s), "| receipts:", len(receipts))
engine.dispose()
