# BEAN Lifelong Continuity — P0 slice (experimental)

> Status: **experimental branch work**. Every qualification result below comes from
> synthetic profiles in automated tests. No outcome for a real person is claimed.
> Published openly with owner authorization as experimental, not proprietary, work.

`bean/continuity` is an owner-controlled, evidence-qualified memory store for a
human, plus a mandatory recall gate that runs before any responder (model,
rule engine, or UI) reasons about a task. It sits **beside** BEAN Core: it does
not modify Core tables, and it folds Core's existing `focused_recall` world
claims into its recall packet when given a Core connection.

## What is implemented

| Spec item (P0) | Implementation | Test evidence |
| --- | --- | --- |
| Candidate layer → Human Memory Main | `consolidation.submit` / `consolidate` / `remember` | contradictory evidence, false-memory injection, corroboration tests |
| Provenance classes | `SourceClass`: firsthand, user-reported, third-party, inference, independently verified | `test_corroboration_is_not_verification` |
| Repetition ≠ verification | Same source repeating adds a count, never confidence | 50× injection stays `unverified`, conf 0.50 |
| Contradictions preserved | Conflicts stored as `contested`; weaker sources record dissent without demoting stronger records | `test_contradictory_evidence_is_preserved_not_overwritten` |
| Change over time | `supersedes_prior` → old record `superseded`, kept as history | 26-year synthetic home-city timeline |
| Persistent correction | Owner `correct()` blocks the wrong value from re-entering | `test_memory_correction_persists` |
| Consent | Health, finance, relationships refused until granted; revoke hides, `purge` deletes | `test_consent_required_and_revocation` |
| Real deletion | Per-record keys; delete = destroy key + ciphertext + index; tombstone kept | `test_data_deletion_is_unrecoverable` |
| Auditability | Hash-chained, **content-free** audit log; `verify_audit()` | `test_audit_chain_detects_tampering` |
| Mandatory recall | `preflight()` + `RecallGate.run()`; responder never runs without a packet | model-replacement and gate tests |
| Penalize rediscovery / repeated questions | Gate flags `redundant_question`, `rediscovery`, `contradicts_established(_decision)`; `continuity_kpis()` | `test_gate_flags_...` |
| Missing context | `unmatched_terms`, `recall_confidence = 0` when nothing is known | `test_missing_context_is_reported_not_invented` |
| Vessel identity | Registered vessels, single-use HMAC challenges, sessions, revocation | `test_unauthorized_and_revoked_vessels`, cross-device test |
| Domain separation for apps (AXIOM) | Grants are principal + domain + **purpose**; apps never learn withheld domains exist | `test_cross_domain_confidentiality_for_apps` |
| Portability / backup / restore | `export_store` (sealed JSON, manifest hash), `restore` (verifies manifest, passphrase, audit chain; replays tombstones) | `test_backup_restore_replays_later_deletions_and_detects_tamper` |
| Model independence / offline | Recall uses no model and no network | `test_model_replacement_keeps_identical_recall`, `test_offline_operation` |

## Honest limits

- **Crypto:** stdlib only (scrypt KDF; HMAC-SHA256 CTR keystream with
  encrypt-then-MAC). A standard construction, but not an audited library. The
  envelope is versioned so stores can migrate to AES-GCM / XChaCha20-Poly1305.
- **Metadata:** domain, kind, status and timestamps are stored unencrypted.
  Subjects, values, reasoning, evidence and source identities are sealed or blinded.
- **Recall is lexical.** It matches words over a blind index. It doesn't do semantic
  search or use embeddings. A question phrased with entirely different words can miss.
- **Independence of sources is assumed from distinct source IDs.** A single
  authenticated vessel could fabricate several "independent" sources. Corroboration
  is therefore capped below `verified`, which requires a verifier reference.
- **Gate checks are structural.** The gate can only check the `questions`,
  `new_findings` and `assertions` a responder declares. It does not parse free text.
- **Older backups** still contain the wrapped keys of records deleted later.
  Deletion holds only if restores replay the owner's `deletion_ledger()`.
- **Schema migration** is a version check (refuses newer schemas). Real migrations
  come with the first schema change.
- **Not done in this slice:** trust scoring per source and the bidirectional challenge
  ledger (P1), the AXIOM adapter (P1), BEANder/EZ Love (P2), and cognitive assistance (P3).

## Minimal use

```python
from bean.continuity import ContinuityStore, Assertion, remember, RecallGate, Response

store = ContinuityStore("owner.db", "owner passphrase")
vessel_id, secret = store.register_vessel("desktop", "desktop")
challenge = store.issue_challenge(vessel_id)
session = store.authenticate(vessel_id, challenge,
                             ContinuityStore.answer_challenge(secret, vessel_id, challenge))

remember(store, session, Assertion(subject="preference.units", value="metric units",
                                   domain="personal", kind="preference",
                                   source_class="user_reported", source_id="owner"))

def responder(task, packet):          # any model or rule engine
    return Response(text="\n".join(packet.summary_lines()))

result = RecallGate(store).run("draw the bracket in my preferred units", responder, session=session)
print(result.packet.summary_lines(), result.violations)
```

Tests: `python -m pytest bean/tests/test_continuity_qualification.py -q`
