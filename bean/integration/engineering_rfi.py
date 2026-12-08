"""Engineering requests for information: traceable, never inventive, human-approved.

When a drawing review finds missing information, the correct action is to ask. This
module turns each gap into a request for information (RFI) that:

- cites the exact requirement text, page, drawing hash, part, revision and purchase order;
- names the downstream steps it blocks (so nobody proceeds on a guess);
- offers a proposed resolution only when another document *in the package* supports it,
  with the citation. Otherwise it says no basis was found; it never suggests a value;
- uses an approved controlled letterhead whose content hash matches its approval record.
  With none configured, the document is an unbranded draft; no organization is invented.

An LLM may draft the cover note. Its draft is rejected, and a deterministic text is used instead,
if it introduces a thread designation, number, specification token, thread series or number word
that is not in the evidence packet (hash digits never count as evidence). Paraphrased values are
not caught, so a person reviews the whole RFI before it is sent. The rejection is recorded.

Sending is never automatic: the RFI becomes an AXIOM proposal a person approves.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from bean.integration.drawing_review import DESIGNATION_RE, THREAD_RE

NUMBER_RE = re.compile(r"(?<![A-Za-z])(\d+(?:[./]\d+)?|\.\d+)")
SPEC_TOKEN_RE = re.compile(r"\b(?:[A-Z]{2,}-?\d[\w.-]*)\b")
# Which downstream steps depend on which kind of requirement.
DEPENDENTS = {"thread": ["CAD tap-drill geometry", "routing: drill and tap operations", "estimate: drill/tap time",
                         "inspection: thread gauge selection", "purchasing: tap tooling"],
              "finish": ["routing: finishing operation", "estimate: finish cost", "inspection: finish verification"],
              "material": ["purchasing: material", "CAD thickness", "estimate: material cost"]}


def _sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


@dataclass(frozen=True)
class ControlledLetterhead:
    template_id: str
    organization: str
    address_lines: tuple
    approved_by: str
    approval_ref: str
    approved_sha256: str        # hash of (template_id, organization, address_lines) at approval

    def content_sha256(self) -> str:
        return _sha([self.template_id, self.organization, list(self.address_lines)])

    def verify(self) -> bool:
        return bool(self.approved_by and self.approval_ref) and self.content_sha256() == self.approved_sha256


def approve_letterhead(template_id, organization, address_lines, *, approved_by, approval_ref) -> ControlledLetterhead:
    """What a document-control owner does once; the hash freezes the approved content."""
    lines = tuple(address_lines)
    return ControlledLetterhead(template_id, organization, lines, approved_by, approval_ref,
                                _sha([template_id, organization, list(lines)]))


def _supporting_evidence(gap: dict, package_texts: dict, requirement: dict | None = None) -> list[dict]:
    """Package documents that state the missing thread, with citations.

    Only a designation whose hole count matches the note counts. ``delegated`` is True only when
    the citing document is the one the drawing note itself references ("PER SYN-STD-12"): then the
    drawing has delegated the value to it. Any other match is a suggestion that a person confirms.
    """
    details = (requirement or {}).get("details", {})
    count, reference = details.get("count"), details.get("reference")
    found = []
    for doc_id, text in package_texts.items():
        for line_no, line in enumerate(text.splitlines(), start=1):
            upper = line.upper()
            if "thread size" in gap["missing"] and (m := THREAD_RE.search(upper)):
                stated = int(m.group("count") or m.group("mcount"))
                if count is not None and stated != count:
                    continue
                found.append({"document": doc_id, "line": line_no, "text": line.strip(), "states": m.group(0),
                              "delegated": bool(reference) and doc_id.upper() == str(reference).upper()})
    return found


def delegated_support(reviewed: dict, package_texts: dict) -> bool:
    """True when every missing item is supplied by the very document the drawing note references."""
    reqs = {r["req_id"]: r for r in reviewed["requirements"]}
    gaps = reviewed["missing_information"]
    return bool(gaps) and all(
        any(c["delegated"] for c in _supporting_evidence(g, package_texts, reqs.get(g["req_id"]))) for g in gaps)


HASH_RE = re.compile(r"\b[0-9a-f]{16,64}\b")
SERIES_RE = re.compile(r"\b(UNC|UNF|UNEF|UNJ\w*|NPT|NPTF|BSPP?|COARSE|FINE)\b")
NUMBER_WORDS = re.compile(r"\b(ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN|TWELVE|HALF|QUARTER|EIGHTH|"
                          r"SIXTEENTH|THIRTY-SECOND)\b")


def _invented(draft: str, packet_text: str) -> list[str]:
    """Tokens in the draft that the evidence packet does not contain.

    Checked: thread designations, numbers (hash digits never count as allowed), spec-like tokens,
    thread series names and number words. Not checked: paraphrased values ("the usual size"), which
    is why the draft is also shown to a person before anything is sent.
    """
    evidence = HASH_RE.sub(" ", packet_text)
    upper = evidence.upper()
    d = draft.upper()
    allowed_numbers = set(NUMBER_RE.findall(evidence))
    bad = [m.group(0) for m in DESIGNATION_RE.finditer(d) if m.group(0) not in upper]
    bad += [n for n in NUMBER_RE.findall(draft) if n not in allowed_numbers]
    bad += [t for t in SPEC_TOKEN_RE.findall(d) if t not in set(SPEC_TOKEN_RE.findall(upper))]
    bad += [w for w in SERIES_RE.findall(d) if not re.search(rf"\b{w}\b", upper)]
    bad += [w for w in NUMBER_WORDS.findall(d) if not re.search(rf"\b{w}\b", upper)]
    return sorted(set(bad))


def draft_rfi(reviewed: dict, purchase_order: dict, *, package_texts: dict | None = None,
              letterhead: ControlledLetterhead | None = None, adapter=None, rfi_number: str = "RFI-0001") -> dict:
    gaps = reviewed["missing_information"]
    if not gaps:
        raise ValueError("no missing information to ask about")
    reqs = {r["req_id"]: r for r in reviewed["requirements"]}
    items = []
    for i, gap in enumerate(gaps, start=1):
        req = reqs.get(gap["req_id"])
        if req is None:     # a discrepancy between documents (e.g. PO vs title block), not a drawing note
            items.append({"item": i, "req_id": gap["req_id"], "drawing_text": gap["text"], "page": None,
                          "question": f"Please confirm {', '.join(gap['missing'])}: {gap['text']}.",
                          "blocks": ["all planning for this order"],
                          "proposed_resolution": {"basis": None, "text": "No value is proposed."}})
            continue
        support = _supporting_evidence(gap, package_texts or {}, req)
        if req["kind"] == "unrecognized_note":
            question = f"Please confirm what the note \"{req['text']}\" requires; BEAN could not interpret it."
        else:
            question = f"Please specify the {', '.join(gap['missing'])} for the note \"{req['text']}\"."
        items.append({
            "item": i, "req_id": gap["req_id"], "drawing_text": req["text"], "page": req["page"],
            "question": question,
            "blocks": DEPENDENTS.get(req["kind"], ["downstream planning"]),
            "proposed_resolution": ({"basis": "package document", "citations": support,
                                     "text": "The package elsewhere states: " + "; ".join(s["states"] for s in support)
                                             + ". Please confirm this applies to the drawing note."}
                                    if support else
                                    {"basis": None, "text": "No document in the package supplies this; "
                                                            "no value is proposed."}),
        })
    header = {"part_number": reviewed["title_block"].get("part_number"),
              "revision": reviewed["title_block"].get("revision"),
              "drawing_sha256": reviewed["pdf_sha256"], "purchase_order": purchase_order.get("po_number")}
    packet = {"header": header, "items": items}
    packet_text = json.dumps(packet, sort_keys=True)
    deterministic = (f"We are reviewing {header['part_number']} revision {header['revision']} for purchase order "
                     f"{header['purchase_order']}. Before planning, cutting or quoting the affected features we need "
                     f"the information below. Work that depends on it is on hold; nothing has been assumed.")
    llm = {"used": False}
    cover = deterministic
    if adapter is not None:
        prompt = ("Write a short, plain, professional cover note for this engineering request for information. "
                  "Do not add any value, size, specification, or number that is not in the packet. Respond as JSON "
                  '{"cover_note": "..."}.\n' + packet_text)
        response = adapter.complete(prompt, context=packet)
        try:
            text = json.loads(response.get("raw_text") or "")["cover_note"]
        except (ValueError, KeyError, TypeError):
            llm = {"used": False, "rejected": "unparseable draft", "adapter": response.get("adapter_name")}
        else:
            invented = _invented(text, packet_text)
            if invented:
                llm = {"used": False, "rejected": "introduced content not in evidence", "invented": invented,
                       "adapter": response.get("adapter_name")}
            else:
                cover, llm = text, {"used": True, "adapter": response.get("adapter_name"),
                                    "model": response.get("model_name")}
    if letterhead is not None and letterhead.verify():
        head = {"status": "controlled", "template_id": letterhead.template_id, "organization": letterhead.organization,
                "address_lines": list(letterhead.address_lines), "approval_ref": letterhead.approval_ref,
                "content_sha256": letterhead.content_sha256()}
    else:
        head = {"status": "draft_unbranded",
                "reason": "no approved controlled letterhead" if letterhead is None
                else "letterhead content does not match its approval record"}
    document = {"schema": "bean.engineering_rfi.v1", "rfi_number": rfi_number, "letterhead": head, **header,
                "cover_note": cover, "items": items, "llm_draft": llm,
                "status": "awaiting_human_approval", "send_permission": "none until approved"}
    document["document_sha256"] = _sha({k: v for k, v in document.items() if k != "document_sha256"})
    return document


def render_text(rfi: dict) -> str:
    head = rfi["letterhead"]
    top = ([head["organization"], *head["address_lines"], f"Controlled template {head['template_id']}"]
           if head["status"] == "controlled" else ["DRAFT: NOT ON CONTROLLED LETTERHEAD"])
    lines = [*top, "", f"REQUEST FOR INFORMATION {rfi['rfi_number']}",
             f"Part {rfi['part_number']} rev {rfi['revision']} | PO {rfi['purchase_order']} | drawing sha256 "
             f"{rfi['drawing_sha256'][:16]}", "", rfi["cover_note"], ""]
    for item in rfi["items"]:
        lines += [f"{item['item']}. [{item['req_id']}, page {item['page']}] \"{item['drawing_text']}\"",
                  f"   {item['question']}", f"   On hold until answered: {', '.join(item['blocks'])}",
                  f"   {item['proposed_resolution']['text']}"]
    return "\n".join(lines) + "\n"


def submit_for_approval(rfi: dict, learning, *, actor: str = "bean") -> str:
    """File the RFI as an AXIOM proposal; a person decides whether it is sent."""
    return learning.propose(
        title=f"{rfi['rfi_number']}: clarification needed on {rfi['part_number']} rev {rfi['revision']}",
        problem_statement="; ".join(f"{i['req_id']} \"{i['drawing_text']}\" lacks required information"
                                    for i in rfi["items"]),
        proposed_change=json.dumps({"kind": "send_rfi", "rfi_number": rfi["rfi_number"],
                                    "document_sha256": rfi["document_sha256"]}, sort_keys=True),
        target_module="engineering",
        evidence=[{"drawing_sha256": rfi["drawing_sha256"], "req_ids": [i["req_id"] for i in rfi["items"]],
                   "document_sha256": rfi["document_sha256"]}],
        validation_plan="The customer's answer is recorded against each REQ id and the drawing review is rerun.",
        rollback_plan="Withdraw the RFI; the affected work stays on hold.", risk_level="low", actor=actor)
