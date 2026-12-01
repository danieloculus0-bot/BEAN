"""Shared speaker attribution contract for BEAN Core.

Anonymous diarization labels are scoped to a recording, never authenticated
identities. Acoustic backends are injected; no model downloads on import.
"""
from dataclasses import dataclass, asdict
from math import isfinite
from typing import Iterable, Mapping


@dataclass(frozen=True)
class SpeakerTurn:
    start: float
    end: float
    speaker: str


def _interval(start, end):
    start, end = float(start), float(end)
    if not (isfinite(start) and isfinite(end) and 0 <= start < end):
        raise ValueError("invalid audio interval")
    return start, end


def attribute(recording_id: str, segments: Iterable[Mapping],
              transcript: Iterable[Mapping], *, backend: str) -> dict:
    """Attach a recording-scoped speaker only if one label covers the turn.

    Provider labels are not names. Gaps, competing speakers, and overlapping
    speech abstain. Never infer speaker identity from transcript wording.
    """
    if not isinstance(recording_id, str) or not recording_id.strip():
        raise ValueError("recording_id required")
    if not isinstance(backend, str) or not backend.strip():
        raise ValueError("backend provenance required")
    turns = []
    labels = {}
    for row in segments:
        start, end = _interval(row["start"], row["end"])
        label = row["speaker"]
        if not isinstance(label, str) or not label.strip():
            raise ValueError("speaker label required")
        turns.append((start, end, label))
    turns.sort()
    normalized = []
    for start, end, label in turns:
        if label not in labels:
            labels[label] = "speaker_%d" % (len(labels) + 1)
        normalized.append(SpeakerTurn(start, end, labels[label]))
    output = []
    for row in transcript:
        start, end = _interval(row["start"], row["end"])
        hits = [s for s in normalized if min(end, s.end) > max(start, s.start)]
        candidates = sorted({s.speaker for s in hits})
        covered = start
        for s in hits:
            if s.start > covered:
                break
            covered = max(covered, s.end)
        assigned = candidates[0] if len(candidates) == 1 and covered >= end else None
        output.append({"start": start, "end": end, "text": str(row["text"]),
                       "speaker_id": assigned, "candidates": candidates,
                       "attribution": "backend_reported" if assigned else "unknown",
                       "identity_verified": False})
    return {"schema": "bean.speaker_attribution.v1", "recording_id": recording_id,
            "backend": backend, "identity_verified": False,
            "segments": [asdict(s) for s in normalized], "transcript": output}


def diarize_audio(audio, pipeline, *, recording_id, transcript, backend):
    """Run an injected pyannote-compatible acoustic pipeline on local audio.

    A configured pipeline may be reused across recordings; labels are still
    recording-local. Accepts a local file or the backend's waveform mapping.
    Exceptions propagate, never fabricate a speaker match.
    """
    result = pipeline(audio)
    annotation = getattr(result, "speaker_diarization", result)
    segments = [{"start": turn.start, "end": turn.end, "speaker": str(label)}
                for turn, _, label in annotation.itertracks(yield_label=True)]
    return attribute(recording_id, segments, transcript, backend=backend)
