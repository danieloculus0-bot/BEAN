"""BEAN's public, bounded Model Context Protocol adapter.

Run from the BEAN repository root after installing the optional MCP SDK:
    python -m pip install "mcp>=2,<3" psutil
    python -m integrations.chatgpt.server

Default address is loopback 127.0.0.1:8000/mcp. A separate HTTPS deployment,
privacy policy, abuse protection, identity verification and directory review
are required before public publication. This demo intentionally has no private
user memory, filesystem access, browser search, credentials, effectors or writes.
"""
from __future__ import annotations

import os
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from bean.integration.public_plugin import (
    audit_claim,
    compare_evidence,
    demo_restart,
    screen_proposal,
)

mcp = MCPServer(
    "bean-evidence-companion",
    version="0.1.0",
    instructions=(
        "BEAN is a bounded evidence and memory engineering prototype. "
        "All submitted source statements are unverified. Never describe a "
        "heuristic verdict as factual verification or an MCP call as a "
        "persistent user memory. Review proposals without executing them."
    ),
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                            idempotentHint=True, openWorldHint=False)


class EvidenceObservation(BaseModel):
    """A submitted label and statement, NOT authenticated source evidence."""

    model_config = ConfigDict(extra="forbid")
    origin: str = Field(min_length=1, max_length=80)
    statement: str = Field(min_length=1, max_length=500)


@mcp.tool(structured_output=True, annotations=ToolAnnotations(
    title="BEAN: Audit a claim", readOnlyHint=True, destructiveHint=False,
    idempotentHint=True, openWorldHint=False,
))
def bean_audit_claim(
    claim: str,
    source_ref: str | None = None,
    evidence_refs: list[str] | None = None,
    confidence: float | None = None,
    falsification_test: str | None = None,
) -> dict[str, Any]:
    """Flag missing evidence, confidence, falsification paths and overclaims.

    Claim limit: 1..1200 chars; source_ref and evidence_refs are unverified.
    BEAN applies its actual rule-based epistemic guard in a disposable local
    database. User-provided source identifiers are NOT authenticated. Even an
    approved heuristic result is NOT independent verification of a fact.
    Do not send credentials, customer records or confidential documents.
    """
    return audit_claim(claim, source_ref, evidence_refs, confidence, falsification_test)


@mcp.tool(structured_output=True, annotations=ToolAnnotations(
    title="BEAN: Compare conflicting statements", readOnlyHint=True,
    destructiveHint=False, idempotentHint=True, openWorldHint=False,
))
def bean_compare_evidence(question: str, observations: list[EvidenceObservation]) -> dict[str, Any]:
    """Triage 1..12 user-supplied origin/statement pairs for disagreement.

    Accept 1..12 observations (origin 1..80 chars, statement 1..500 chars).
    No extra keys, including caller-asserted verification, are accepted.
    Example observations: [{"origin":"report A","statement":"machine ready"},
    {"origin":"report B","statement":"machine offline"}]. BEAN's actual
    evidence bridge keeps every claim UNVERIFIED even if sources agree.
    Never infer authenticated facts from the user's source labels.
    """
    return compare_evidence(question, [item.model_dump() for item in observations])


@mcp.tool(structured_output=True, annotations=ToolAnnotations(
    title="BEAN: Screen a proposed plan", readOnlyHint=True,
    destructiveHint=False, idempotentHint=True, openWorldHint=False,
))
def bean_screen_proposal(
    summary: str,
    steps: list[str],
    evidence_refs: list[str] | None = None,
    uncertainties: list[str] | None = None,
) -> dict[str, Any]:
    """Run BEAN's real, limited proposal heuristics without performing actions.

    A pass is NOT a security certification, professional review, or permission
    to execute anything. Flagged claims should be checked by a human.
    """
    return screen_proposal(summary, steps, evidence_refs, uncertainties)


@mcp.tool(structured_output=True, annotations=ToolAnnotations(
    title="BEAN: Demonstrate durable memory", readOnlyHint=True,
    destructiveHint=False, idempotentHint=True, openWorldHint=False,
))
def bean_demo_restart() -> dict[str, Any]:
    """Demonstrate BEAN's real two-session SQLite event and proposal persistence.

    Uses fictional data and the mock reasoning adapter. The temporary DB is
    deleted, and there is NO remembered user state between plugin calls.
    """
    return demo_restart()



# Explicit opt-in: these are REAL local writes, unlike the four default
# disposable read-only demonstrations. Never advertise them on a public host.
LOCAL_MEMORY_ENABLED = os.getenv("BEAN_LOCAL_MEMORY_ENABLED", "0") == "1"
if LOCAL_MEMORY_ENABLED:
    from bean.integration.local_mcp_memory import (
        remember as _remember_local, recall as _recall_local,
        status as _local_memory_status,
    )

    @mcp.tool(structured_output=True, annotations=ToolAnnotations(
        title="BEAN: Remember a note locally", readOnlyHint=False,
        destructiveHint=False, idempotentHint=False, openWorldHint=False,
    ))
    def bean_remember_local(topic: str, note: str) -> dict[str, Any]:
        """Persist a note ONLY when the visitor explicitly asks BEAN to remember.

        The note is stored in this computer's actual BEAN Core SQLite event
        ledger, not browser memory. It remains UNVERIFIED. Do not save account
        credentials, medical details, secrets or information from other users.
        Always confirm with the caller before recording private information.
        """
        return _remember_local(topic, note)

    @mcp.tool(structured_output=True, annotations=ToolAnnotations(
        title="BEAN: Recall local notes", readOnlyHint=True,
        destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def bean_recall_local(query: str, limit: int = 10) -> dict[str, Any]:
        """Search the last 48 hours of this single local user's saved notes.

        Returns exact unverified notes and explicit no-match or conflict
        results. Never fabricate memories or treat notes as verified facts.
        """
        return _recall_local(query, limit=limit)

    @mcp.tool(structured_output=True, annotations=ToolAnnotations(
        title="BEAN: Local memory status", readOnlyHint=True,
        destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def bean_local_memory_status() -> dict[str, Any]:
        """Report the actual BEAN SQLite-backed memory sessions and limits."""
        return _local_memory_status()


# Explicit opt-in: ASK / TELL / KNOW against the ONE persistent BEAN Core (real writes). Uses the running
# Core server when BEAN_CORE_URL + BEAN_CORE_TOKEN are set (recommended), otherwise opens BEAN_CORE_HOME
# directly. BEAN_MCP_APP_ID names this MCP client (e.g. "claude", "chatgpt"); it must be registered.
CORE_INTERFACE_ENABLED = os.getenv("BEAN_CORE_INTERFACE_ENABLED", "0") == "1"
if CORE_INTERFACE_ENABLED:
    _MCP_APP = os.getenv("BEAN_MCP_APP_ID", "claude")
    if os.getenv("BEAN_CORE_URL"):
        from bean.interface.client import BeanClient as _BeanClient
        _core_client = _BeanClient()

        def _core(op, **body):
            return getattr(_core_client, op)(**body)
    else:
        # BEAN Core's SQLite connections are per-thread: create and use it on ONE worker thread.
        from concurrent.futures import ThreadPoolExecutor as _Pool
        from bean.interface import BeanCore as _BeanCore
        _core_thread = _Pool(max_workers=1, thread_name_prefix="bean-core")
        _core_local = _core_thread.submit(_BeanCore).result()

        def _core(op, **body):
            return _core_thread.submit(lambda: getattr(_core_local, op)(_MCP_APP, **body)).result()

    @mcp.tool(structured_output=True, annotations=ToolAnnotations(
        title="BEAN: Ask which method to use", readOnlyHint=False,
        destructiveHint=False, idempotentHint=False, openWorldHint=False,
    ))
    def bean_ask(task_kind: str, situation: dict[str, Any], options: dict[str, float | None],
                 stakes: dict[str, float] | None = None, description: dict[str, Any] | None = None,
                 explore: bool = True, request_ref: str | None = None) -> dict[str, Any]:
        """Ask BEAN's persistent Core to choose among methods for a task, with confidence and reasons.

        options maps method names to declared costs ("ask": null means asking a person). The answer has a
        decision_id: report the result later with bean_tell so BEAN learns. BEAN may also list needs
        (information it wants), investigations and learning opportunities. Never send secrets or customer data.
        """
        return _core("ask", task_kind=task_kind, situation=situation, options=options, stakes=stakes,
                     description=description, explore=explore, request_ref=request_ref)

    @mcp.tool(structured_output=True, annotations=ToolAnnotations(
        title="BEAN: Tell the outcome of a decision", readOnlyHint=False,
        destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def bean_tell(decision_id: str, success: bool | None = None, source: str | None = None,
                  shadow: dict[str, bool] | None = None, evidence_refs: list[str] | None = None,
                  note: str | None = None) -> dict[str, Any]:
        """Report what happened for a decision_id and who judged it; BEAN records and reports what it learned.

        Only report outcomes actually observed or checked; say who checked them in source.
        """
        return _core("tell", decision_id=decision_id, success=success, source=source, shadow=shadow,
                     evidence_refs=evidence_refs or [], note=note)

    @mcp.tool(structured_output=True, annotations=ToolAnnotations(
        title="BEAN: What do you know?", readOnlyHint=True,
        destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def bean_know(topic: str | None = None, decision_id: str | None = None) -> dict[str, Any]:
        """BEAN's evidence-levelled beliefs about a topic, the full trace of a decision, or (no arguments) its
        agenda: decisions awaiting outcomes, open questions and patterns it has noticed about itself."""
        body = {k: v for k, v in (("topic", topic), ("decision_id", decision_id)) if v}
        return _core("know", **body)


def main() -> None:
    port_raw = os.getenv("BEAN_MCP_PORT", "8000")
    try:
        port = int(port_raw)
    except ValueError as exc:
        raise ValueError("BEAN_MCP_PORT must be a valid TCP port") from exc
    if not 1 <= port <= 65535:
        raise ValueError("BEAN_MCP_PORT must be between 1 and 65535")
    host = os.getenv("BEAN_MCP_HOST", "127.0.0.1")
    if LOCAL_MEMORY_ENABLED:
        # Local filesystem notes must not be mixed across anonymous visitors.
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("Local memory requires loopback; no anonymous public writes")
        from bean.integration.local_mcp_memory import _path
        _path(None)  # Fail at startup if the operator didn't select a DB.
    if host not in ("127.0.0.1", "localhost", "0.0.0.0"):
        raise ValueError("Use a supported loopback or explicit deployment bind host")
    mcp.run(
        transport="streamable-http",
        host=host, port=port,
        stateless_http=True, json_response=True,
        max_request_body_size=32768,
    )


if __name__ == "__main__":
    main()
