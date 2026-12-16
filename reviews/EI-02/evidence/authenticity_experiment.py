"""Scratch experiment: integrity (hash chain) vs authenticity (signatures). Synthetic data only.

Models who can write rows, and whether a verifier that holds a public key from
outside the database accepts or rejects each event. Key custody is modeled
by WHERE the private key lives, not by a real HSM.
"""
import json
from datetime import UTC, datetime

from bantay.audit.ledger import GENESIS_HASH, _digest, _payload
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)


def make_event(seq, prev, decision_id, decision="allow"):
    p = _payload(sequence=seq, policy_decision_id=decision_id, event_type="authorization",
                 actor_id="synthetic-analyst-001", action="synthetic.record.read",
                 resource_id="SYN-RECORD-001", matter_id="SYN-MATTER-001", decision=decision,
                 reason_code="ok", policy_version="v1", correlation_id="exp",
                 occurred_at=NOW)
    return {"prev": prev, "payload": p, "hash": _digest(prev, p)}


def signed_bytes(ev):
    # What the signer commits to: previous hash + canonical payload + computed hash.
    return json.dumps({"prev": ev["prev"], "hash": ev["hash"], "payload": ev["payload"]},
                      sort_keys=True, separators=(",", ":")).encode()


def verify(ev, trusted_public_keys):
    """Integrity check (hash recomputation) AND authenticity check (signature)."""
    if _digest(ev["prev"], ev["payload"]) != ev["hash"]:
        return "reject: hash mismatch"
    sig = ev.get("signature")
    if sig is None:
        return "reject: unsigned"
    for pk in trusted_public_keys:
        try:
            pk.verify(sig, signed_bytes(ev))
            return "accept: valid signature from trusted key"
        except InvalidSignature:
            continue
    return "reject: no trusted key verifies this signature"


results = []
def record(name, who, result, note):
    results.append({"scenario": name, "capability": who, "verifier_result": result, "note": note})

# Trusted signer key is generated outside the database and only its public half is given to the verifier.
signer_key = Ed25519PrivateKey.generate()
trusted = [signer_key.public_key()]

# Honest event, created by the signing boundary.
honest = make_event(1, GENESIS_HASH, "11111111-1111-1111-1111-111111111111")
honest["signature"] = signer_key.sign(signed_bytes(honest))
record("H0 honest event", "signing boundary", verify(honest, trusted), "baseline")

# A1: DB-only forgery with valid hash chain and no signature (what D1 showed passes chain checks).
a1 = make_event(2, honest["hash"], "22222222-2222-2222-2222-222222222222")
chain_only = "chain PASS" if _digest(a1["prev"], a1["payload"]) == a1["hash"] else "chain FAIL"
record("A1 forged row, valid hash chain, unsigned", "database owner (INSERT + head UPDATE)",
       verify(a1, trusted), "hash-chain-only result: " + chain_only + "; signature requirement blocks it")

# A2: forgery signed by an attacker's own key (attacker has DB access only).
attacker_key = Ed25519PrivateKey.generate()
a2 = make_event(2, honest["hash"], "22222222-2222-2222-2222-222222222223")
a2["signature"] = attacker_key.sign(signed_bytes(a2))
record("A2 forged row signed with attacker-held key", "database owner, no signing key",
       verify(a2, trusted), "key not in trust store")

# A3: signing key stored where the application process can read it (custody failure).
app_held_key = signer_key  # application config holds the same private key
a3 = make_event(2, honest["hash"], "22222222-2222-2222-2222-222222222224", decision="allow")
a3["signature"] = app_held_key.sign(signed_bytes(a3))
record("A3 key readable by application process", "application process compromise",
       verify(a3, trusted), "signature valid: whoever can read the key can sign anything")

# A4: genuine signed event, then tamper contents and re-hash (attacker lacks the key).
a4 = dict(honest)
a4["payload"] = dict(honest["payload"], decision="deny")
a4["hash"] = _digest(a4["prev"], a4["payload"])
record("A4 tamper + recompute hash, keep old signature", "database owner",
       verify(a4, trusted), "signature covers the content, so the rewrite is caught")

# A5: replay the genuine event at a new sequence with a new prior hash.
a5 = make_event(3, honest["hash"], honest["payload"]["policy_decision_id"])
a5["payload"]["sequence"] = 3
a5["hash"] = _digest(a5["prev"], a5["payload"])
a5["signature"] = honest["signature"]
record("A5 replay genuine signature at new position", "database owner",
       verify(a5, trusted), "signature covers prior hash and payload")

# A6: a compromised signer signs a false payload. Signatures prove key use, not truth.
a6 = make_event(2, honest["hash"], "22222222-2222-2222-2222-222222222225", decision="deny")
a6["signature"] = signer_key.sign(signed_bytes(a6))
record("A6 compromised signer signs false decision", "signer key holder",
       verify(a6, trusted), "accepted: authenticity of the signer is not correctness of the content")

print(json.dumps(results, indent=1))
