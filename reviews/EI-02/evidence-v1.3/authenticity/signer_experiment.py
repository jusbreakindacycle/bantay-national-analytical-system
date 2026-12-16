"""SCRATCH experiment: can a legitimate signing service authenticate fabricated decisions?
Real policy code (evaluate_policy) and real seeded facts (read from the disposable synthetic DB).
Single-model, synthetic only. Key custody is modeled by which object holds the private key.
"""
import json, os, sys, hashlib, time
from dataclasses import dataclass, field
from datetime import UTC, datetime
import psycopg
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from bantay.authorization.policy import (ActorContext, MatterContext, PolicyInput,
                                         SYNTHETIC_RECORD_READ, evaluate_policy)

DSN = os.environ["DSN"]
NOW = datetime.now(UTC)

def load_facts():
    """Independent authorization facts (read-only snapshot from the synthetic DB)."""
    facts = {"actors": {}, "matters": {}}
    with psycopg.connect(DSN) as c, c.cursor() as cur:
        cur.execute("select actor_id, role, is_active, is_synthetic from synthetic_actors")
        for a, r, act, syn in cur.fetchall():
            facts["actors"][a] = dict(actor_id=a, role=r, is_active=act, is_synthetic=syn)
        cur.execute("select matter_id, status, purpose_code, legal_basis_reference, authorized_actor_ids, "
                    "allowed_actions, allowed_resource_ids, expires_at, is_synthetic from synthetic_matters")
        for row in cur.fetchall():
            m = row[0]
            facts["matters"][m] = dict(matter_id=m, status=row[1], purpose_code=row[2], legal_basis_reference=row[3],
                                       authorized_actor_ids=list(row[4]), allowed_actions=list(row[5]),
                                       allowed_resource_ids=list(row[6]), expires_at=row[7], is_synthetic=row[8])
    return facts

def decide(facts, actor_id, matter_id, resource_id, purpose, basis):
    a = facts["actors"].get(actor_id); m = facts["matters"].get(matter_id)
    ac = ActorContext(actor_id=a["actor_id"], role=a["role"], is_active=a["is_active"], is_synthetic=a["is_synthetic"]) if a else None
    mc = MatterContext(matter_id=m["matter_id"], status=m["status"], purpose_code=m["purpose_code"],
                       legal_basis_reference=m["legal_basis_reference"], authorized_actor_ids=tuple(m["authorized_actor_ids"]),
                       allowed_actions=tuple(m["allowed_actions"]), allowed_resource_ids=tuple(m["allowed_resource_ids"]),
                       expires_at=m["expires_at"] if m["expires_at"].tzinfo else m["expires_at"].replace(tzinfo=UTC),
                       is_synthetic=m["is_synthetic"]) if m else None
    r = evaluate_policy(PolicyInput(environment="synthetic", actor=ac, matter=mc, action=SYNTHETIC_RECORD_READ,
                                    resource_id=resource_id, purpose_code=purpose, legal_basis_reference=basis, requested_at=NOW))
    return r.decision, r.reason_code

def canon(event):
    body = {k: event[k] for k in ("sequence", "actor_id", "matter_id", "resource_id", "decision", "reason_code", "event_id")}
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()

# ---- Verifier: outside the application; holds ONLY the signer's public key ----
class Verifier:
    def __init__(self, pub): self.pub = pub; self.seen_ids = set()
    def accept(self, event):
        try: self.pub.verify(bytes.fromhex(event["signature"]), canon(event))
        except (InvalidSignature, KeyError, ValueError): return "reject: signature invalid or missing"
        if event["event_id"] in self.seen_ids: return "reject: duplicate event_id (replay)"
        self.seen_ids.add(event["event_id"])
        return "accept: valid signature by trusted signer key"

purpose = "SYNTHETIC_PROCUREMENT_INTEGRITY_REVIEW"; basis = "SYNTHETIC_AUTHORITY_REFERENCE_ONLY"

class OracleSigner:
    """Signs any event body an authenticated application submits. Restricted only by identity."""
    def __init__(self, key): self.key = key
    def sign(self, app_identity, body):
        if app_identity != "app-runtime": return {"error": "unauthenticated"}
        ev = dict(body); ev["signature"] = self.key.sign(canon(ev)).hex(); return ev

class PolicySigner:
    """Accepts one typed operation. Re-derives the decision from its OWN fact source; signs only if it matches."""
    OPS = {"authorize_record_read"}
    def __init__(self, key, facts_source, budget=5):
        self.key = key; self.facts_source = facts_source; self.budget = budget; self.used = {}; self.seq = 0
    def sign(self, app_identity, op, req):
        if app_identity != "app-runtime": return {"error": "unauthenticated"}
        if op not in self.OPS: return {"error": f"operation '{op}' not permitted"}
        n = self.used.get(req["actor_id"], 0)
        if n >= self.budget: return {"error": "signing budget exhausted for actor"}
        self.used[req["actor_id"]] = n + 1
        facts = self.facts_source()
        d, reason = decide(facts, req["actor_id"], req["matter_id"], req["resource_id"], purpose, basis)
        if d != req["claimed_decision"]:
            return {"error": f"claimed decision '{req['claimed_decision']}' does not match authoritative decision '{d}' ({reason})"}
        self.seq += 1
        ev = {"sequence": self.seq, "actor_id": req["actor_id"], "matter_id": req["matter_id"],
              "resource_id": req["resource_id"], "decision": d, "reason_code": reason,
              "event_id": hashlib.sha256(f"{time.time_ns()}{req['actor_id']}".encode()).hexdigest()[:16]}
        ev["signature"] = self.key.sign(canon(ev)).hex(); return ev

facts0 = load_facts()
trusted_key = Ed25519PrivateKey.generate()
verifier = Verifier(trusted_key.public_key())
results = []
def rec(case, claim, result, note): results.append({"case": case, "what_is_tested": claim, "result": result, "note": note})

def req(actor, matter, claimed, resource="SYN-RECORD-001"):
    return {"actor_id": actor, "matter_id": matter, "resource_id": resource, "claimed_decision": claimed}

# S0: legitimate allow
oracle = OracleSigner(trusted_key)
policy = PolicySigner(trusted_key, lambda: facts0)
d0, r0 = decide(facts0, "synthetic-analyst-001", "SYN-MATTER-001", "SYN-RECORD-001", purpose, basis)
rec("S0 legitimate allow", "baseline", f"authoritative decision={d0} ({r0})", "both signers should sign")
e = policy.sign("app-runtime", "authorize_record_read", req("synthetic-analyst-001", "SYN-MATTER-001", "allow"))
rec("S0 policy signer signs legitimate allow", "authentication of a legitimate key operation", verifier.accept(e), "verifier accepts")

# X1: fabricated ALLOW on an expired matter, compromised app asks the ORACLE
fab = dict(sequence=99, actor_id="synthetic-analyst-001", matter_id="SYN-MATTER-EXPIRED", resource_id="SYN-RECORD-001",
           decision="allow", reason_code="fabricated", event_id="fab-x1")
ev = oracle.sign("app-runtime", fab)
rec("X1 oracle signs fabricated allow (expired matter)", "signature by authorized key != legitimate decision",
    verifier.accept(ev), "FALSE ACCEPTANCE: signature valid, decision not authorized by policy")
dX1, rX1 = decide(facts0, "synthetic-analyst-001", "SYN-MATTER-EXPIRED", "SYN-RECORD-001", purpose, basis)
rec("X1 authoritative decision for same request", "policy truth", f"{dX1} ({rX1})", "the signature contradicts this")

# X1b: same fabricated request to the POLICY signer
e = policy.sign("app-runtime", "authorize_record_read", req("synthetic-analyst-001", "SYN-MATTER-EXPIRED", "allow"))
rec("X1b policy signer on same fabricated allow", "signer re-derives the decision", e.get("error", verifier.accept(e)), "refused: signer does not sign a claim it cannot re-derive")

# X2: fabricated allow for an inactive actor
fab2 = dict(fab, actor_id="synthetic-disabled-001", matter_id="SYN-MATTER-001", event_id="fab-x2")
rec("X2 oracle signs fabricated allow (inactive actor)", "signature != decision", verifier.accept(oracle.sign("app-runtime", fab2)), "FALSE ACCEPTANCE")
e = policy.sign("app-runtime", "authorize_record_read", req("synthetic-disabled-001", "SYN-MATTER-001", "allow"))
rec("X2b policy signer on inactive actor", "signer re-derives", e.get("error", verifier.accept(e)), "refused")

# X3: the authorization FACTS are compromised (in-memory snapshot modified), policy signer signs
import copy
facts_bad = copy.deepcopy(facts0); facts_bad["matters"]["SYN-MATTER-EXPIRED"]["expires_at"] = datetime(2031, 1, 1, tzinfo=UTC)
policy_bad = PolicySigner(trusted_key, lambda: facts_bad)
e = policy_bad.sign("app-runtime", "authorize_record_read", req("synthetic-analyst-001", "SYN-MATTER-EXPIRED", "allow"))
rec("X3 facts source compromised; policy signer signs", "trust moves to the fact source", e.get("error", verifier.accept(e)), "signer is only as trustworthy as its fact source and its write-protection")

# X4: operation outside the allowed set (arbitrary signing)
rec("X4 oracle signs arbitrary bytes as 'checkpoint'", "unrestricted signing oracle", verifier.accept(oracle.sign("app-runtime", {"sequence": 7, "event_id": "arb", "actor_id": "x", "matter_id": "y", "resource_id": "z", "decision": "allow", "reason_code": "checkpoint", "signature": None})), "oracle has no operation restriction")
rec("X4b policy signer asked for 'sign_checkpoint'", "typed operations only", policy.sign("app-runtime", "sign_checkpoint", req("x","y","allow")).get("error"), "refused")

# X5: replay of a genuine signed event
g = policy.sign("app-runtime", "authorize_record_read", req("synthetic-analyst-001", "SYN-MATTER-001", "allow"))
rec("X5 replay of genuine event (first time)", "replay", verifier.accept(g), "accepted once")
rec("X5 replay of same genuine event (second time)", "replay", verifier.accept(g), "rejected by duplicate event_id, not by signature")

# X6: altered content after signing (attacker changes decision)
tam = dict(g); tam["decision"] = "deny"; tam["event_id"] = "tamper-x6"
rec("X6 altered decision after signing", "integrity of signed content", verifier.accept(tam), "rejected: signature covers decision")

# X7: budget exhaustion
blocked = None
for i in range(6):
    r = policy.sign("app-runtime", "authorize_record_read", req("synthetic-analyst-002", "SYN-MATTER-001", "deny"))  # authoritative decision for this actor is deny
    if "error" in r: blocked = r["error"]; break
rec("X7 repeated requests past budget", "rate limit on signing", blocked or "no limit hit", "budget of 5 per actor; calls 1-5 signed deny events matching authoritative decision")

print(json.dumps(results, indent=1))
