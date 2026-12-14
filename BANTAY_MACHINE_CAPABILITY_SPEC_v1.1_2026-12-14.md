# BANTAY --- Machine Capability Specification v1.1

## Discovery Intelligence, Continuous Analytical Intelligence, and Person-of-Interest Analysis

**Baseline:** 14 December 2026\
**Status:** Proposed logical architecture. This document does not
authorize collection, access, monitoring, investigation, or processing
of real-world personal data.\
**Relationship to v1.0:** Extends the BANTAY Final Foundation v1.0;
retains its constitutional, governance, human-rights, privacy, security,
and institutional principles.

------------------------------------------------------------------------

## 1. Purpose and mission

BANTAY combines two capabilities in one independently governed national
analytical capability:

1.  **Broad, purpose-bound discovery:** identify relevant persons,
    organizations, assets, events, records, relationships, and patterns
    across information environments to which BANTAY has lawful and
    documented access.
2.  **Independent evidence and institutional-integrity analysis:** test
    authenticity, completeness, provenance, consistency, and
    interpretation; examine institutional handling; and scrutinize
    BANTAY's own operations.

This specification completes three previously underspecified
capabilities:

-   Discovery and entity-resolution engine.
-   Continuous analytical intelligence engine.
-   Person-of-interest analytical workspace and lifecycle.

They are coordinated services operating over a common authorization,
evidence, provenance, and audit foundation---not three independent
surveillance systems.

> BANTAY exists to discover, analyze and verify relevant information
> across authorized national information environments, identify
> otherwise hidden relationships and patterns, independently examine
> evidence and institutional conduct, and expose inaccuracies,
> manipulation, conflicts of interest and abuse of authority. Its
> analytical capabilities shall operate independently of the
> institutions under examination, subject to constitutional rights,
> lawful authority, due process and independent oversight.
>
> BANTAY must be capable of investigating the integrity of its own
> operations. No institution should be able to demand that the machine
> accept its conclusions without examination. No administrator should be
> able to silently rewrite its findings. No AI model should be able to
> turn an inference into an established fact.

**Broad discovery means searching and analyzing the full range of
relevant, lawfully accessible sources for a defined and authorized
purpose.** It does not mean unrestricted access to all government,
commercial, communications, location, financial, biometric, or personal
information; population-wide tracking; or permanent dossiers on every
person. A newly discovered person or entity may be examined only when
materially connected to the authorized matter, with documented
relevance, proportionality, provenance, and review.

## 2. Non-negotiable design principles

1.  Purpose before access: every query, connector, and analytical
    operation requires a declared purpose, legal basis, scope,
    authority, and expiry or review date.
2.  No universal access credential or master key.
3.  Source institutions retain authoritative records unless lawful
    transfer or preservation applies.
4.  Discovery is not proof; a match, association, anomaly, or model lead
    is not evidence of guilt.
5.  Evidence, source assertions, and analytical inferences remain
    separate.
6.  No autonomous arrest, search, seizure, interception, prosecution,
    asset restriction, or coercive action.
7.  Corrections create versioned events; prior records remain auditable.
8.  Significant findings require independent challenge.
9.  BANTAY's queries, access, models, outputs, operators, and
    administrators are themselves auditable.
10. When authority, identity, or source integrity is uncertain,
    consequential access or use is denied or paused pending review.

## 3. Capability A --- Discovery and entity-resolution engine

### 3.1 Objective

Discover and connect relevant information across authorized sources,
starting from a legitimate question, matter, event, entity, or record.
Reveal relevant connections not known to the requesting analyst while
preventing unbounded expansion into unrelated people or records.

### 3.2 Source classes

Subject to source-specific legal authority, agreements, technical
controls, and security accreditation:

-   Public government records and publications.
-   Official corporate, procurement, licensing, court, regulatory, and
    organizational records where lawful access permits.
-   Government case-management and evidence records explicitly
    authorized for the matter.
-   Financial and beneficial-ownership information only through the
    legal authority and procedures governing each source.
-   Digital forensic artifacts lawfully acquired by an authorized body.
-   Cybersecurity incident and threat information shared under
    applicable authority and protocols.
-   Documents, datasets, images, video, and other evidence submitted by
    authorized users.
-   Other protected information only where specific legal authority and
    prescribed access procedures permit it.

A source registry records its owner/controller, classification,
sensitivity, permitted purpose, legal basis, access method, retention
rule, storage restrictions, quality limitations, and responsible
contact. Technical availability never establishes legal permission.

### 3.3 Source-access tiers

-   **Tier 0 --- Public:** public information, subject to applicable
    law, privacy, terms, and purpose restrictions.
-   **Tier 1 --- Authorized institutional:** documented inter-agency
    agreement, statutory authority, or other valid legal basis; limited
    to approved fields and purposes.
-   **Tier 2 --- Protected case material:** matter-specific
    authorization, named case, scope, expiry, and designated personnel.
-   **Tier 3 --- Judicially/statutorily restricted:** required warrant,
    court order, statutory authorization, or other prescribed process
    must be verified. BANTAY cannot authorize itself.
-   **Tier 4 --- Prohibited/unavailable:** no valid authority, outside
    approved purpose, or unlawful use. Access is refused and the refusal
    logged without retaining prohibited content.

### 3.4 Discovery workflow

1.  Authorized user submits a defined analytical question or matter.
2.  Authorization gateway validates identity, role, purpose, legal
    basis, matter, scope, source permissions, expiry, and external
    authorization.
3.  Query planner identifies only eligible sources and fields.
4.  Connectors retrieve the minimum relevant information permitted.
5.  Each item receives source identifier, acquisition event, timestamp,
    integrity metadata, and provenance.
6.  Entity resolution proposes possible matches with explanations and
    limitations.
7.  Relationship analysis builds a time-bounded graph of documented and
    inferred relationships.
8.  Analysts review material matches and false-match risks.
9.  Results include findings, non-findings, uncertainty, source
    limitations, and reproducible query record.
10. Access and derived artifacts remain subject to retention,
    correction, review, and deletion rules.

### 3.5 Entity resolution

The engine may compare names, aliases, official identifiers,
organizational roles, dates, addresses, and other legally accessible
attributes. It must not silently merge records because names or
attributes appear similar.

Every candidate match must show: - Candidate entities and source
records. - Matching and conflicting attributes. - Missing or low-quality
attributes. - Matching method and version. - Confidence band and known
error limitations. - Whether the match is deterministic, probabilistic,
or analyst-confirmed. - Reviewer identity and decision. - Correction and
unmerge mechanism.

A probabilistic match is never presented as verified identity.
High-impact identity matches require human confirmation against reliable
source records. The system preserves the possibility that records refer
to different people.

### 3.6 Relationship graph

Every edge is labelled as: - Directly documented. - Asserted by a source
but not independently verified. - Analytical/inferred. - Temporal
co-occurrence. - Shared attribute that does not establish a
relationship. - Disputed or disproven.

Each edge carries provenance, time validity, source, evidentiary status,
and confidence. Graph proximity never implies culpability, coordination,
or knowledge. Graph traversal cannot expand access into a new source or
data category without fresh authorization.

### 3.7 Outputs

Candidate and verified entity matches; relationship and event graph;
source coverage and missing-source report; relevant records with
provenance; contradiction candidates; false-match warnings; query/access
audit manifest; analyst-reviewed lead report.

### 3.8 Exclusions

No default population-wide identification or tracking; universal social
graph; generalized dossier on all residents; inference of criminality
from protected traits or association; unauthorized access to
communications, financial, location, biometric, or device data;
circumvention of warrants, encryption, provider procedures, or access
controls; or treatment of anonymous tips, leaked datasets, scraped
personal data, or unverified material as authoritative evidence.

## 4. Capability B --- Continuous analytical intelligence engine

### 4.1 Objective

Continuously analyze approved source feeds and authorized matter updates
for meaningful changes, emerging relationships, contradictions, and
integrity anomalies. Continuous operation is limited to sources,
purposes, fields, and periods explicitly approved. It is not continuous
monitoring of the population.

### 4.2 Operating modes

-   **Scheduled review:** approved source checked at a justified
    interval.
-   **Event-driven update:** approved source sends a change, case
    update, record amendment, or incident notification.
-   **Time-bounded heightened monitoring:** only with specific legal
    authority, documented necessity, scope, approval, and expiry;
    enhanced review; no automatic extension.
-   **Manual refresh:** authorized analyst requests review of an
    existing matter.

### 4.3 Event processing

For each authorized event, the engine validates source identity and
message integrity; checks authorization; records source and receipt
times; compares with prior authorized state; identifies material
changes, duplicates, corrections, late arrivals, and conflicts; reruns
only relevant rules; generates a provenance-linked alert; routes it to a
human reviewer; records disposition; and preserves history under
retention rules.

### 4.4 Alert categories

Evidence integrity; identity integrity; relationship change; temporal
inconsistency; source reliability; institutional process anomaly;
analytical contradiction; authorization anomaly; and model integrity.

An alert is a review request, not a finding of wrongdoing.

Every alert explains what changed, source, relevance to the approved
purpose, underlying evidence, whether it is fact/assertion/inference,
confidence and error modes, plausible benign explanations, what would
confirm or disprove it, reviewer, and rule/model version.

### 4.5 Quality and fail-safe behavior

Measure false positives, false negatives where testable, duplicate
alerts, missed events, latency, reviewer overrides, and disparate error
rates. If authorization, source integrity, clock synchronization, model
version, or audit logging cannot be verified, pause the affected path,
preserve the failure record, and notify an independent control function.
Never silently continue in a degraded-trust state.

## 5. Capability C --- Person-of-interest analytical workspace

### 5.1 Objective

Provide an evidence-backed, continuously reviewable workspace for a
person or entity relevant to a specific lawful matter. It supports
analysis; it does not create legal status, declare guilt, or authorize
investigative powers.

### 5.2 Entry conditions

A workspace requires: - A specific legitimate matter or statutory
function. - Documented factual basis for relevance. - Requesting
authority and accountable official. - Legal basis and declared
purpose. - Permitted sources and fields. - Scope, start date, review
date, and expiry. - Required judicial/external authorization for
restricted information. - Privacy and human-rights review appropriate to
sensitivity and impact. - Correction, challenge, closure, and retention
process.

A name in a public record, contact list, relationship graph, anonymous
tip, or model output is not alone sufficient.

### 5.3 Workspace modules

**Identity and disambiguation:** candidate identity records, verified
identifiers, alias/transliteration handling, conflicts, false-match
risks, provenance, and confirmation status.

**Matter relevance:** issue examined, factual basis, scope, exclusions,
legal basis, review and expiry.

**Evidence ledger:** original reference and custodian, acquisition
authority/method, integrity metadata, custody events, derivative
artifacts, transformations, authentication status, and limitations.

**Timeline:** source and receipt times, conflicting timestamps,
uncertain dates, gaps, and versioned corrections.

**Relationship analysis:** documented, inferred, disputed, and disproven
links with source, temporal validity, and context.

**Hypothesis register:** neutral testable hypothesis; supporting
evidence; contradicting evidence; missing evidence; alternatives;
falsification conditions; analyst and independent reviewer.

**Institutional handling:** access/change history, authorization,
required procedures, omissions, alteration, delay, challenge, and
declared/managed conflicts.

**Decisions and referrals:** human decision, accountable official,
reasons, supporting records, referral destination, and legal basis. No
automated enforcement decision.

### 5.4 Lifecycle

1.  Lead received and source recorded; not presumed true.
2.  Authorized human assesses matter relevance.
3.  Scope, purpose, access, expiry, and safeguards approved.
4.  Identity resolved and false-match risk assessed.
5.  Authorized evidence developed with provenance.
6.  Competing hypotheses tested; supporting and contradicting evidence
    sought.
7.  Independent reviewer challenges the analysis.
8.  Matter closed, narrowed, lawfully renewed, or referred.
9.  Correction, dispute, and remedy process made available as legally
    appropriate.
10. Data retained, restricted, archived, or deleted under lawful
    schedules.

### 5.5 No person score

No opaque suspicion, criminality, dangerousness, or generalized risk
score for a person. BANTAY may assess a particular proposition or
evidence item---identity match confidence, source reliability,
authenticity status, contradiction status, or evidence
completeness---but these are not judgments of guilt, character, or
dangerousness.

### 5.6 Adverse and exculpatory evidence parity

Contradictory and exculpatory evidence must be first-class material.
Reports cannot be finalized until material contradictions, gaps,
identity uncertainty, and alternatives are documented. Independent
reviewer signs off or records dissent.

## 6. Shared analytical foundation

### Authorization and policy engine

Every query, source access, export, model operation, and user action is
evaluated against identity, role, purpose, legal basis, matter, source,
field, sensitivity, jurisdiction, expiry, and external authorization.
Deny by default; least privilege; separation of duties; just-in-time
access; time-limited credentials; emergency access only where law
permits and with retrospective independent review.

### Provenance and evidence ledger

Each source item and derivative has a stable identifier, source
owner/custodian, acquisition event/time, legal authority reference,
integrity metadata, transformation history, access/disclosure history,
evidentiary status, and retention/disposal rule. Hashes detect
post-acquisition changes; they do not prove source truth or lawful
collection.

### Knowledge graph and temporal store

Represent entities, events, records, relationships, assertions, and
provenance. Support temporal validity, uncertainty, disputed edges,
source-specific visibility, and matter-level access controls.

### Model and rules registry

Every model, rule, prompt template, and feature pipeline has owner,
purpose, approved/prohibited use, version, data lineage where
applicable, validation, limitations, bias/error testing, change
approval, rollback, monitoring, and retirement criteria. No operational
personal data used for model training by default; any exception needs
separate legal basis, necessity, privacy/security review, and governance
approval.

### Independent verification

High-impact findings require a second review path. A second AI model is
not automatically independent if it shares data, architecture, prompts,
or failure modes. Preserve dissent and material disagreement.

## 7. Security and anti-capture architecture

-   Separate identity administration, source authorization, analytical
    operations, audit custody, and cryptographic key custody.
-   No single administrator can grant themselves access, alter audit
    history, change models, and approve resulting output.
-   Hardware-backed key protection where justified, split custody,
    documented recovery.
-   Append-only, tamper-evident audit records with independent
    replication and periodic verification.
-   Log reads, searches, exports, failed access, privilege changes,
    model changes, administrative actions, and emergency access.
-   Protect audit records from the administrators being audited.
-   Dual authorization for especially sensitive access and bulk exports.
-   Data minimization, field-level controls, encryption, segmentation,
    and source-specific retention.
-   Independent penetration tests, insider-threat exercises,
    supply-chain reviews, and recovery tests.
-   Protected whistleblower and incident channel outside operational
    command.

Tamper-evident records do not defeat collusion, compromised endpoints,
false source data, or compromised keys. Independent custody, external
audit, legal accountability, and tested recovery remain necessary.

## 8. Rights, governance, and prohibited capabilities

BANTAY must not: - Conduct population-wide identification or tracking by
default. - Access private communications, device contents, financial
records, location data, or protected records without the legal process
required for that source. - Bypass judicial authorization, provider
processes, source controls, or encryption. - Treat protected traits,
political beliefs, religion, lawful association, journalism, advocacy,
or proximity as indicators of criminality. - Create generalized person
scores or automated watchlists. - Determine guilt, dangerousness, or
legal liability. - Trigger arrest, search, seizure, surveillance,
prosecution, account restriction, or other coercive action. - Conceal
uncertainty, dissent, exculpatory evidence, or model limitations. -
Retain information indefinitely without lawful basis. - Permit an
investigated institution to control the evidence record or suppress
findings. - Investigate its own serious misconduct without external
independent oversight.

Required safeguards: privacy and human-rights impact assessments before
operational processing; source-specific legal basis; independent privacy
and rights oversight; judicial review where required; notice/correction
where lawful and safe; complaint, appeal, remedy, and redress;
independent annual audit and public transparency reporting subject to
lawful redactions; special protections for privileged communications,
journalists and sources, minors, victims, witnesses, and vulnerable
persons.

## 9. Philippine legal and institutional constraints

This is not a legal opinion. Philippine counsel and competent
authorities must validate each power and data flow. Assess at minimum:

-   1987 Constitution, particularly Article III: due process,
    unreasonable searches and seizures, privacy of communications, and
    rights of accused persons.
-   RA 10173, Data Privacy Act, and IRR: lawful basis, transparency,
    legitimate purpose, proportionality, accuracy, retention, security,
    and data-subject rights.
-   RA 10175, Cybercrime Prevention Act: procedures for preservation,
    disclosure, search, seizure, and examination of computer data.
-   RA 11479, Anti-Terrorism Act: specific authorization and judicial
    procedures for surveillance powers under the Act.
-   Applicable bank secrecy, AML, financial privacy, evidence, records
    management, procurement, and classification laws.
-   RA 12254, E-Governance Act, and IRR: EGMP/PGIF alignment,
    interoperability, and government security standards.
-   EO 119 (2026) and applicable classification/cloud-residency rules,
    subject to authoritative legal interpretation.
-   Mandates of Ombudsman, COA, CHR, NICA/NIC, PNP, NBI, DOJ, AMLC, NPC,
    DICT, NCERT/CERT-PH, courts, and other relevant institutions.

Constitutional ambition itself grants no access or investigative power.
Each must be expressly created or recognized by valid law and exercised
through prescribed procedures.

## 10. Logical reference architecture

1.  User and analyst workspaces.
2.  Identity, authentication, and privileged-access management.
3.  Authorization and legal-policy decision service.
4.  Source registry and connector gateway.
5.  Federated query and event-ingestion layer.
6.  Evidence vault and provenance ledger.
7.  Entity-resolution service.
8.  Relationship and temporal graph.
9.  Continuous event-processing and alert service.
10. Person-of-interest matter workspace.
11. Forensic and document-analysis services.
12. Hypothesis and contradiction-analysis service.
13. Model and rules registry.
14. Independent audit and verification service.
15. Reporting, referral, correction, and redress service.
16. External oversight interface.

Source systems remain authoritative. BANTAY stores only what is
necessary and legally permitted. Each source independently authenticates
requests and enforces disclosure rules. Federated access is not
unrestricted remote access.

## 11. Synthetic demonstrator

Use only fictional people, organizations, transactions, records, events,
and institutional actions. No real agency integrations or real personal,
classified, sensitive, or operational information.

### Test scenario

A fictional procurement matter includes similar names causing false
matches; fabricated procurement and transaction records; conflicting
dates/time zones; a document with known modification history; incomplete
chain of custody; a false relationship inferred from shared address; a
source that corrects an earlier statement; an investigator who omits
contradictory evidence; an attempted unauthorized administrative change;
and a model update that changes an output.

### Required demonstrations

1.  Discover relevant authorized records without exceeding
    authorization.
2.  Detect the false identity match and preserve separate identities.
3.  Distinguish documented links from inference.
4.  Detect a material source correction without erasing history.
5.  Display supporting and contradictory evidence side by side.
6.  Identify custody gaps and unexplained record changes.
7.  Trace model update and affected outputs.
8.  Detect and preserve unauthorized administrative attempt.
9.  Enable independent reproduction of a material finding.
10. Produce a report separating known, unknown, disputed, inferred, and
    unestablished matters.

### Proposed acceptance gates (not achieved results)

-   100% of test source accesses authorized or explicitly denied and
    logged.
-   100% of material outputs linked to provenance.
-   Zero seeded false identity matches presented as verified identities.
-   100% of seeded material contradictions surfaced.
-   100% of seeded unauthorized administrative changes detected, or test
    fails.
-   100% of material model-version changes traceable to affected
    outputs.
-   100% of reports distinguish facts, source assertions, and
    inferences.
-   Independent reviewers reproduce all designated critical findings.
-   No output triggers autonomous enforcement.
-   Usability and latency measured against documented baselines.

A safety-critical failure blocks progression. Aggregate accuracy cannot
compensate for a critical rights or authorization failure.

## 12. Delivery sequence and stop conditions

**Phase 0 --- Legal and institutional feasibility:**
constitutional/statutory analysis; map existing powers and duplication;
identify authority for each source class; consult institutions and
independent privacy, rights, judicial, technical, academic, and
civil-society experts. Stop if the mandate cannot be reconciled with
rights and existing jurisdiction.

**Phase 1 --- Synthetic architecture validation:** build no-live-data
demonstrator; test all three engines and shared controls; independent
red-team and rights review. Stop if authorization, provenance, identity
resolution, or audit integrity fails.

**Phase 2 --- Authorized shadow evaluation:** only after lawful sponsor,
written authority, data-sharing arrangements, security accreditation,
privacy assessment, and oversight. Narrow, non-operational evaluation;
no influence on live enforcement or adjudication. Stop if incremental
value is not demonstrated.

**Phase 3 --- Limited operational capability:** requires express legal
authority, appropriations, procurement compliance, institutional
readiness, independent oversight, and tested redress. Expand only by
separately approved source, purpose, and capability.

**Phase 4 --- Independent renewal:** periodic external evaluation of
necessity, proportionality, accuracy, effectiveness, bias, security,
rights impact, and capture. Access expires or requires renewal unless
affirmatively justified. Sunset capabilities that no longer demonstrate
necessity and public value.

## 13. Final capability definition

BANTAY is designed to: 1. Discover relevant information across
authorized national information environments. 2. Identify and
disambiguate relevant persons and entities. 3. Discover documented
relationships, events, and patterns. 4. Continuously analyze approved
source updates for material changes and anomalies. 5. Maintain
matter-specific, evidence-backed person-of-interest workspaces. 6.
Examine digital, documentary, financial, organizational, and other
lawfully accessible evidence. 7. Reconstruct timelines and identify
contradictions, omissions, and provenance gaps. 8. Generate and test
competing hypotheses. 9. Examine institutional handling, access,
alteration, and possible interference. 10. Preserve reproducible
findings, dissent, corrections, and uncertainty. 11. Independently
scrutinize its own users, administrators, models, access, and outputs.
12. Produce accountable analytical referrals without autonomous coercive
authority.

**The intended result is a powerful national analytical machine, not an
unchecked national surveillance authority.**

## 14. Final status

  -----------------------------------------------------------------------
  Item                                Status
  ----------------------------------- -----------------------------------
  Mission and integrated two-engine   Defined
  vision                              

  Discovery engine                    Specified at logical capability
                                      level

  Continuous analytical engine        Specified at logical capability
                                      level

  Person-of-interest workspace        Specified at logical capability
                                      level

  Shared evidence and provenance      Specified
  foundation                          

  Authorization and oversight         Specified as design requirements
  requirements                        

  Philippine legal authority for each Requires formal legal opinion
  source                              

  Constitutional establishment        Requires constitutional process

  Agency sponsorship and validation   Not obtained

  Production source access            Not authorized

  Synthetic demonstrator              Proposed; not yet evaluated against
                                      this specification

  Operational readiness               Not established
  -----------------------------------------------------------------------

**Decision:** This document completes the conceptual and logical design
of the three missing Machine capabilities. It does not establish legal
powers, agency access, sponsorship, technical validation, or operational
readiness. The next legitimate engineering activity is a synthetic
demonstrator evaluated against the acceptance gates above, in parallel
with formal legal and institutional feasibility work.

------------------------------------------------------------------------

## Public legal references

-   [1987 Constitution of the Republic of the Philippines --- Official
    Gazette](https://officialgazette.gov.ph/constitutions/1987-constitution/)
-   [Republic Act No. 10173 --- Data Privacy Act --- National Privacy
    Commission](https://privacy.gov.ph/data-privacy-act/)
-   [Data Privacy Act Implementing Rules and Regulations ---
    NPC](https://privacy.gov.ph/implementing-rules-regulations-data-privacy-act-2012/)
-   [Republic Act No. 10175 --- Cybercrime Prevention Act --- DOJ Office
    of
    Cybercrime](https://cybercrime.doj.gov.ph/republic-act-no-10175-cybercrime-prevention-act-of-2012/)
-   [Republic Act No. 11479 --- Anti-Terrorism Act ---
    LawPhil](https://lawphil.net/statutes/repacts/ra2020/ra_11479_2020.html)
-   [Implementing Rules and Regulations of RA 12254 ---
    LawPhil](https://lawphil.net/statutes/repacts/ra2026/irr_12254_2026.html)
-   [NPC Advisory Opinion No. 2026-002 --- Requests for Personal Data
    from Government
    Agencies](https://privacy.gov.ph/wp-content/uploads/2026/05/NPC-Advisory-Opinion-No-2026-002_Redacted-1.pdf)