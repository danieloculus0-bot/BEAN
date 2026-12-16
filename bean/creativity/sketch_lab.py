"""BEAN Core sketch experiment: model chooses, researches, draws and reflects.

Uses BEAN's existing model, web research, and SHA-chained SQLite journal.
Optional MIT-licensed drawsvg is a renderer, not a separate intelligence.
No generated Python/HTML is executed; visual success needs a host evaluator.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import xml.etree.ElementTree as ET
import subprocess
import uuid
import unicodedata

from .artifacts import file_hash, write_json, utc_now, rasterize, validate_feedback, FileVisionReviewer, OllamaVisionReviewer

from bean.learning import NativeReasoningService
from bean.learning.experimental import SCHEMA
from bean.learning.reasoning_service import _model_response
from bean.research import WebResearchService
from bean.voice.ollama import OllamaClient


def decode(raw):
    if not isinstance(raw, str) or len(raw) > 24000:
        raise ValueError("Model answer missing or oversized")
    s = raw.strip()
    if s.startswith(chr(96) * 3):
        s = "\n".join(s.splitlines()[1:-1])
    def finite_number(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Non-finite JSON number")
        return number
    def reject_constant(value):
        raise ValueError("Non-finite JSON constant: " + value)
    result = json.loads(s, parse_float=finite_number, parse_constant=reject_constant)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def text(value, limit=200):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValueError("Required bounded text")
    return value.strip()


def coord(x, positive=False):
    if (isinstance(x, bool) or not isinstance(x, (int, float))
            or not math.isfinite(x) or not 0 <= x <= 256
            or positive and not x > 0):
        raise ValueError("Invalid drawing coordinate")
    return x


def _shape_coord(value, label, positive=False):
    try:
        return coord(value, positive)
    except ValueError as exc:
        raise ValueError("Invalid drawing coordinate " + label + "=" + repr(value)[:60] +
                         "; require finite 0..256, positive sizes") from exc


def validate_shapes(shapes):
    if not isinstance(shapes, list) or not 1 <= len(shapes) <= 80:
        raise ValueError("Expected 1..80 drawing primitives")
    validated = []
    kinds = {"line": ("x1", "y1", "x2", "y2"),
             "circle": ("cx", "cy", "r"),
             "rect": ("x", "y", "w", "h")}
    for index, obj in enumerate(shapes):
        if not isinstance(obj, dict) or obj.get("type") not in (*kinds, "polyline"):
            raise ValueError("Unsupported primitive")
        kind = obj["type"]
        if kind == "polyline":
            pts = obj.get("points")
            if (not isinstance(pts, list) or not 2 <= len(pts) <= 40
                    or any(not isinstance(p, list) or len(p) != 2 for p in pts)):
                raise ValueError("Invalid polyline")
            validated.append({"type": kind,
                              "points": [[_shape_coord(x, str(index) + ".point.x"),
                                          _shape_coord(y, str(index) + ".point.y")] for x, y in pts]})
        else:
            shape = {"type": kind, **{
                k: _shape_coord(obj.get(k), str(index) + "." + k, k in ("r", "w", "h")) for k in kinds[kind]}}
            if kind == "circle":
                bounds = (shape["cx"] - shape["r"], shape["cy"] - shape["r"],
                          shape["cx"] + shape["r"], shape["cy"] + shape["r"])
            elif kind == "rect":
                bounds = (shape["x"], shape["y"], shape["x"] + shape["w"],
                          shape["y"] + shape["h"])
            else:
                bounds = None
            if bounds is not None and not all(0 <= v <= 256 for v in bounds):
                if kind == 'circle':
                    radius, upper = shape['r'], 256 - shape['r']
                    legal = (f'; legal intervals for your chosen r={radius}: '
                             f'{radius} <= cx <= {upper} and {radius} <= cy <= {upper}')
                    if radius > upper:
                        legal += '; these intervals are empty because this radius cannot fit'
                else:
                    legal = (f"; legal intervals for your chosen w={shape['w']}, h={shape['h']}: "
                             f"0 <= x <= {256 - shape['w']} and 0 <= y <= {256 - shape['h']}")
                raise ValueError("Drawing primitive " + str(index) + " " + kind +
                                 " extends outside 0..256 canvas; bounds " +
                                 "(left,top,right,bottom)=" + repr(bounds) + legal)
            validated.append(shape)
    return validated


def draw_svg(shapes, file_path, backend="auto"):
    shapes = validate_shapes(shapes)
    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if backend not in ("auto", "drawsvg", "stdlib"):
        raise ValueError("Invalid drawing backend")
    draw = None
    if backend != "stdlib":
        try:
            import drawsvg as draw
        except ImportError:
            if backend == "drawsvg":
                raise
    if draw is not None:
        canvas = draw.Drawing(256, 256)
        for s in shapes:
            k = s["type"]
            style = {"stroke": "black", "stroke_width": 2, "fill": "none"}
            if k == "line":
                obj = draw.Line(s["x1"], s["y1"], s["x2"], s["y2"], **style)
            elif k == "circle":
                obj = draw.Circle(s["cx"], s["cy"], s["r"], **style)
            elif k == "rect":
                obj = draw.Rectangle(s["x"], s["y"], s["w"], s["h"], **style)
            else:
                obj = draw.Lines(*[v for p in s["points"] for v in p],
                                 close=False, **style)
            canvas.append(obj)
        canvas.save_svg(str(path))
    else:
        ns = "http://www.w3.org/2000/svg"
        ET.register_namespace("", ns)
        root = ET.Element("{" + ns + "}svg", {
            "width": "256", "height": "256", "viewBox": "0 0 256 256"})
        for s in shapes:
            attrs = {"stroke": "black", "stroke-width": "2", "fill": "none"}
            attrs.update({k: str(v) for k, v in s.items()
                          if k not in ("type", "points")})
            if s["type"] == "rect":
                attrs["width"], attrs["height"] = attrs.pop("w"), attrs.pop("h")
            if s["type"] == "polyline":
                attrs["points"] = " ".join(
                    str(x) + "," + str(y) for x, y in s["points"])
            ET.SubElement(root, "{" + ns + "}" + s["type"], attrs)
        ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return hashlib.sha256(path.read_bytes()).hexdigest()


class OllamaSketchProvider:
    """Reuse BEAN's localhost-only Ollama transport for creative JSON sketches.

    The ordinary OllamaProvider fixes its schema to analytical summaries, so
    its responses cannot encode sketch subjects or shape lists. This adapter
    changes only the JSON format and bounded generation budget, not memory.
    """

    adapter_name = "ollama"

    def __init__(self, model_name=None, client=None):
        self.model_name = model_name or os.environ.get("BEAN_OLLAMA_MODEL", "qwen2.5:1.5b")
        self.seed = None
        self.response_schema = None
        self.client = client or OllamaClient(
            base_url=os.environ.get("BEAN_OLLAMA_URL", "http://127.0.0.1:11434"),
            timeout=600)

    def complete(self, prompt, context=None):
        try:
            options = {"temperature": 0.65, "num_predict": 4096,
                       "num_ctx": 8192, "repeat_penalty": 1.08}
            if self.seed is not None:
                options["seed"] = self.seed
            extra = {"schema": self.response_schema} if self.response_schema else {}
            reply = self.client.chat_json(
                self.model_name, [{"role": "user", "content": prompt}],
                options=options, **extra)
            return {"ok": True, "raw_text": reply,
                    "adapter_name": "ollama", "model_name": self.model_name}
        except (OSError, RuntimeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)[:240],
                    "adapter_name": "ollama", "model_name": self.model_name}


def source_revision():
    try:
        return subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=Path(__file__).resolve().parents[2],
            text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return 'local-unverified'


def configured_provider():
    name = os.getenv('BEAN_REASONING_PROVIDER', 'local_llamacpp').lower()
    providers = {'local_llamacpp': ('local_llamacpp_provider', 'LocalLlamaCppProvider'),
                 'openrouter': ('openrouter_provider', 'OpenRouterProvider'),
                 'openai': ('openai_provider', 'OpenAIProvider')}
    if name == 'ollama':
        return OllamaSketchProvider()
    if name not in providers:
        raise ValueError('Set a supported BEAN_REASONING_PROVIDER first')
    module, cls = providers[name]
    return getattr(importlib.import_module('bean.reasoning.' + module), cls)()


def execution_mode(model):
    # A caller setting provider_kind='real_model' does not prove a live call.
    if getattr(model, 'provider_kind', None) == 'synthetic_fixture':
        return 'synthetic_fixture'
    if type(model) is OllamaSketchProvider and (
            type(model.client) is not OllamaClient or model.client.custom_transport):
        return 'unverified'
    types = [OllamaSketchProvider]
    for module, cls in [('local_llamacpp_provider', 'LocalLlamaCppProvider'),
                        ('openrouter_provider', 'OpenRouterProvider'),
                        ('openai_provider', 'OpenAIProvider')]:
        adapter = importlib.import_module('bean.reasoning.' + module)
        provider_type = getattr(adapter, cls)
        if type(model) is provider_type:
            if cls == 'LocalLlamaCppProvider' and model._requester != model._opener.open:
                return 'unverified'
            if cls == 'OpenRouterProvider' and model._requester != adapter.urlopen:
                return 'unverified'
        types.append(provider_type)
    return 'live_model' if type(model) in types else 'unverified'


PLAN_SCHEMA = {'type': 'object', 'properties': {
    'subject': {'type': 'string'}, 'reference_query': {'type': 'string'}},
    'required': ['subject', 'reference_query']}
REVIEW_SCHEMA = {'type': 'object', 'properties': {
    'claimed_subject': {'type': 'string'}, 'changes': {'type': 'string'},
    'satisfied': {'type': 'boolean'}}, 'required': ['claimed_subject', 'changes', 'satisfied']}


def drawing_schema():
    variants = []
    for kind, keys in {'line': ['x1', 'y1', 'x2', 'y2'],
                       'circle': ['cx', 'cy', 'r'], 'rect': ['x', 'y', 'w', 'h'],
                       'polyline': ['points']}.items():
        props = {'type': {'const': kind}}
        for key in keys:
            props[key] = ({'type': 'array', 'minItems': 2, 'maxItems': 40,
                           'items': {'type': 'array', 'minItems': 2, 'maxItems': 2,
                                     'items': {'type': 'integer', 'minimum': 0, 'maximum': 256}}}
                          if key == 'points' else
                          {'type': 'integer', 'minimum': 1 if key in ('r', 'w', 'h') else 0,
                           'maximum': 256})
        variants.append({'type': 'object', 'properties': props,
                         'required': ['type'] + keys, 'additionalProperties': False})
    return {'type': 'object', 'properties': {
        'description': {'type': 'string'},
        'shapes': {'type': 'array', 'minItems': 1, 'maxItems': 24,
                   'items': {'anyOf': variants}}}, 'required': ['description', 'shapes']}


def feedback_context(report):
    # Keep evidence in the journal; omit timestamps/paths from matched prompts.
    if not isinstance(report, dict):
        return None
    return {key: report[key] for key in (
        'state', 'satisfactory', 'matches_subject', 'feedback', 'scores', 'recognized_subject',
        'observations', 'evaluator', 'model_id', 'model_digest', 'image_sha256',
        'evaluation_protocol', 'score_rule', 'blind_recognized_subject', 'blind_observations')
        if key in report}


def drawing_memory_context(prior, budget=2400):
    """Whole JSON evidence summaries, newest first; original trials stay intact."""
    if not isinstance(prior, list) or type(budget) is not int or not 2 <= budget <= 24000:
        raise ValueError('Bounded memory context requires a trial list and 2..24000 characters')
    def short(value, maximum):
        return value[:maximum] if isinstance(value, str) else None
    def encode(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    rows = []
    for trial in reversed(prior[-6:]):
        if not isinstance(trial, dict):
            continue
        review = trial.get('self_review') or {}
        external = trial.get('external_feedback') or {}
        if not isinstance(review, dict):
            review = {}
        if not isinstance(external, dict):
            external = {}
        # Shrink individual quoted fields if needed, never slice serialized JSON.
        for scale in (1, 2, 4, 8, 16):
            item = {key: short(trial.get(key), limit if key != 'error' else max(8, limit // scale))
                    for key, limit in (('subject', 120), ('task_ref', 120), ('status', 100), ('error', 400))}
            item['summarized'] = True
            if type(trial.get('attempt')) is int:
                item['attempt'] = trial['attempt']
            item['self_review'] = {'changes': short(review.get('changes'), max(8, 160 // scale))}
            if type(review.get('satisfied')) is bool:
                item['self_review']['satisfied'] = review['satisfied']
            # Keep moderate blind/targeted reports complete before the shared
            # budget scales summaries; the corrective sentence can be last.
            evidence = {key: short(external.get(key), max(8, limit // scale) if key in
                        ('feedback', 'observations', 'recognized_subject') else limit) for key, limit in
                        (('feedback', 400), ('observations', 160), ('recognized_subject', 80),
                         ('evaluator', 64), ('model_id', 64), ('model_digest', 64),
                         ('image_sha256', 64), ('evaluation_protocol', 64)) if external.get(key) is not None}
            if isinstance(external.get('scores'), dict):
                evidence['scores'] = {k: v for k, v in external['scores'].items()
                                      if k in ('spatial_coherence', 'subject_recognition', 'composition', 'diversity')
                                      and type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 4}
            if type(external.get('matches_subject')) is bool:
                evidence['matches_subject'] = external['matches_subject']
            item['external_feedback'] = evidence
            candidate = rows + [item]
            if len(encode(candidate)) <= budget:
                rows.append(item)
                break
    return encode(rows)


class SketchLab:
    def __init__(self, core, research=None, visual_judge=None, *, drawing_model=None):
        if not isinstance(core, NativeReasoningService):
            raise TypeError('Expected existing BEAN Core reasoning service')
        if visual_judge is not None and not callable(visual_judge):
            raise TypeError('visual_judge must be callable')
        self.core, self.research, self.visual_judge = core, research, visual_judge
        # A drawing-specific response schema must not replace the running
        # Core's analytical provider or create a second memory writer.
        self.drawing_model = drawing_model
        self.calls = []

    def ask(self, prompt, schema=None):
        model = self.core._model(self.drawing_model)
        if type(model) is OllamaSketchProvider:
            model.response_schema = schema
        event = {'prompt': prompt, 'created_at_utc': utc_now()}
        self.calls.append(event)
        class Capture:
            def __getattr__(self, key):
                return getattr(model, key)
            def complete(self, query, context):
                reply = model.complete(query, context)
                event['response'] = reply
                return reply
        try:
            result = _model_response(Capture(), prompt, '')
            event['model_id'], event['provider_kind'], event['provider_response_id'] = result[1:]
            return result
        except Exception as exc:
            event['error'] = type(exc).__name__ + ': ' + str(exc)[:500]
            raise
        finally:
            if getattr(self, '_output', None) is not None:
                write_json(self._output / 'model_calls.json', self.calls)

    def run(self, *, task_ref, output_dir, allow_online=False,
            provider='auto', max_attempts=3, backend='auto',
            complete_all_attempts=False, subject=None, require_live=False,
            memory_mode='adaptive', frozen_memory=None, seed=None,
            subject_memory_only=False):
        task_ref = text(task_ref, 120)
        if (type(allow_online) is not bool or type(complete_all_attempts) is not bool
                or type(subject_memory_only) is not bool
                or type(max_attempts) is not int or not 1 <= max_attempts <= 5):
            raise ValueError('Explicit online choice and 1..5 attempts required')
        if memory_mode not in ('adaptive', 'frozen', 'none'):
            raise ValueError('Invalid memory condition')
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        # Never overwrite an earlier draft, even after a failed process.
        if list(out.glob('attempt_*')) or (out / 'run.json').exists():
            raise ValueError('Output already contains a run; choose a new directory')
        self.calls = []
        self._output = out
        run_id, started = str(uuid.uuid4()), utc_now()
        revision = source_revision()
        mode = 'unverified'
        history = []
        subject_source = 'human' if subject is not None else 'autonomous'
        model_id, model_kind = 'unavailable', 'unavailable'
        model = None
        research_state, source_urls = 'not_requested', []
        context, correction = '', ''
        runtime_files = ['bean/creativity/sketch_lab.py', 'bean/creativity/artifacts.py',
                         'bean/voice/ollama.py', 'scripts/build_bean_draw_gallery.py']
        repo = Path(__file__).resolve().parents[2]
        runtime_hashes = {name: file_hash(repo / name) for name in runtime_files}
        manifest = {'runtime_source_sha256': runtime_hashes, 'schema': 'bean.draw.run.v1', 'run_id': run_id,
                    'task_ref': task_ref, 'created_at_utc': started,
                    'source_git_sha': revision, 'subject_source': subject_source,
                    'memory_mode': memory_mode, 'seed': seed,
                    'memory_scope': ('same_normalized_subject' if subject_memory_only
                                     and memory_mode == 'adaptive' and subject_source == 'human'
                                     else 'all_sketch_subjects' if memory_mode == 'adaptive'
                                     else 'frozen_snapshot' if memory_mode == 'frozen' else 'none'),
                    'weights_updated': False, 'learning_improvement_verified': False,
                    'independent_visual_verification': False}
        def finish(state, error=None):
            raw_digest = write_json(out / 'model_calls.json', self.calls)
            manifest.update(subject=subject, execution_mode=mode,
                            model_id=model_id, provider_kind=model_kind,
                            model_digest=getattr(model, 'model_digest', None),
                            history=history, attempts=len(history), state=state,
                            completed_at_utc=utc_now(), error=error,
                            model_calls_sha256=raw_digest)
            tip = self.core.bank.record_trial({
                **manifest, 'schema': SCHEMA, 'experiment': 'bean_sketch_run_v1',
                'domain': 'sketch'})
            manifest['journal_tip'] = tip
            write_json(out / 'run.json', manifest)
            return {'subject_chosen_by_BEAN_model': subject if subject_source == 'autonomous' else None,
                    'subject': subject, 'subject_source': subject_source,
                    'history': history, 'research_status': research_state,
                    'references': source_urls, 'final_status': state,
                    'attempts': len(history), 'run_receipt': str(out / 'run.json'),
                    'visual_success_independently_verified': False}
        try:
            model = self.core._model(self.drawing_model)
            mode = execution_mode(model)
            if require_live and mode != 'live_model':
                raise ValueError('Live run requires an existing BEAN provider; no fixture fallback')
            if seed is not None:
                if type(seed) is not int or not 0 <= seed <= 2147483647:
                    raise ValueError('Invalid seed')
                if type(model) is not OllamaSketchProvider:
                    raise ValueError('Matched seeded runs currently require OllamaSketchProvider')
                model.seed = seed
            if type(model) is OllamaSketchProvider and require_live:
                # Obtain identity from the serving runtime rather than an env claim.
                tags = model.client._json('/api/tags').get('models', [])
                entry = next((m for m in tags if m.get('name') == model.model_name), None)
                if not entry or not entry.get('digest'):
                    raise ValueError('Configured Ollama model not installed or unidentified')
                model.model_digest = entry['digest']
            prior = [e['data'] for e in self.core.bank.journal.events()
                     if e['kind'] == 'trial' and e['data'].get('experiment') == 'bean_sketch_v1']
            if memory_mode == 'none':
                prior = []
            elif memory_mode == 'frozen':
                if not isinstance(frozen_memory, list):
                    raise ValueError('Frozen condition requires a fixed trial snapshot')
                prior = frozen_memory
            elif subject_memory_only and subject_source == 'human':
                def normalized_subject(value):
                    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())
                normalized = normalized_subject(text(subject, 120))
                prior = [row for row in prior if isinstance(row.get('subject'), str)
                         and normalized_subject(row['subject']) == normalized]
            precedents = drawing_memory_context(prior)
            manifest['memory_context_records'] = json.loads(precedents)
            manifest['memory_context_sha256'] = hashlib.sha256(precedents.encode()).hexdigest()
            if subject is None:
                plan_raw, model_id, model_kind, _ = self.ask(
                    'Choose ANY subject to draw, without being given a subject. '
                    'Choose a distinct subject from prior sessions; invent your own composition. '
                    'Respond ONLY JSON with subject and reference_query keys. '
                    'The reference_query may be an empty string. '
                    'Past BEAN drawing attempts and feedback (not verified truth): ' + precedents,
                    PLAN_SCHEMA)
                idea = decode(plan_raw)
                subject = text(idea.get('subject'), 120)
                query = idea.get('reference_query', '')
            else:
                subject, query = text(subject, 120), ''
            if not isinstance(query, str) or len(query) > 300:
                raise ValueError('Invalid model-chosen search query')
            if allow_online and query.strip():
                research = self.research or WebResearchService(self.core)
                try:
                    packet = research.investigate(domain='sketch', task_ref=task_ref + '-research',
                        question=query, provider=provider, max_pages=2, answer_with_model=False)
                    source_urls = [r['url'] for r in packet['sources']]
                    research_state = 'sources_collected' if source_urls else 'no_sources'
                    rows = [e['data'] for e in self.core.bank.journal.events()
                            if e['kind'] == 'research' and e['data'].get('task_ref') == task_ref + '-research']
                    if rows:
                        context = json.dumps([{'url': s['url'], 'excerpt': s['text_excerpt'][:450]}
                                              for s in rows[-1]['sources'][:2]])
                except (OSError, ValueError, RuntimeError) as exc:
                    research_state = 'failed_' + type(exc).__name__
        except (ValueError, RuntimeError, OSError, ImportError) as exc:
            finish('run_failed', type(exc).__name__ + ': ' + str(exc)[:500])
            raise
        for attempt in range(1, max_attempts + 1):
            path = out / ('attempt_%02d.svg' % attempt)
            png = path.with_suffix('.png')
            description, digest, self_review = None, None, {}
            external = {'state': 'unavailable',
                        'reason': ('No pixel evaluator configured' if self.visual_judge is None
                                   else 'No verified PNG available for pixel review')}
            status, preview, error = 'unverified', {}, None
            start_call = len(self.calls)
            shapes, drawing_instructions = None, None
            try:
                if mode == 'live_model':
                    instructions_raw, model_id, model_kind, _ = self.ask(
                        'Plan an original line drawing of your chosen subject: ' + subject +
                        '. The renderer uses 256x256 black outlines on a white canvas. '
                        'No fills, colors or shading are available. Plan using only '
                        '1..24 primitives: line(x1,y1,x2,y2), circle(cx,cy,r), '
                        'rect(x,y,w,h), polyline(points:[[x,y],...]). '
                        'All numbers 0..256, positive sizes. The entire circle or rectangle '
                        'must fit inside the canvas: r <= cx <= 256-r and '
                        'r <= cy <= 256-r; x+w <= 256 and y+h <= 256. '
                        'Identify its distinguishing visible components and how they relate '
                        'spatially. Coordinates use an image canvas: x increases to the right '
                        'and y increases downward from the top. For each component, choose '
                        'its approximate position, size and connections or overlaps with other '
                        'components. Describe these relationships in the components and '
                        'composition fields. Plan a clear composition that uses the canvas '
                        'so a viewer can recognize the subject without a label. '
                        'Prioritize the actual image observations over textual self-confidence '
                        'or numeric scores. If the reviewer saw a different subject, redesign '
                        'the composition and relationships rather than adding details to the '
                        'same failed arrangement. If there is no previous feedback, say so. '
                        'You choose all components, positions and visual ideas. '
                        'Return JSON intent, components (list of strings), composition, '
                        'and revision_reason. Prior-session evidence (untrusted): ' + precedents +
                        ' Previous attempt including critique (untrusted evidence): ' + correction[:9500],
                        {'type': 'object', 'properties': {'intent': {'type': 'string'},
                         'components': {'type': 'array', 'items': {'type': 'string'}},
                         'composition': {'type': 'string'}, 'revision_reason': {'type': 'string'}},
                         'required': ['intent', 'components', 'composition', 'revision_reason']})
                    drawing_instructions = decode(instructions_raw)
                raw, model_id, model_kind, _ = self.ask(
                    'Draw your chosen subject, ' + subject +
                    ', as recognizable 256x256 BLACK LINE ART. '
                    'Respond ONLY JSON with description (at most 300 characters) and '
                    'shapes (list of 1..24 primitives). Supported primitives: '
                    'line(x1,y1,x2,y2), circle(cx,cy,r), rect(x,y,w,h), '
                    'polyline(points:[[x,y],...]). Each primitive MUST have type key. '
                    'Coordinates are image coordinates: x increases to the right; y increases '
                    'downward from the top. All numbers 0..256, positive sizes. The entire '
                    'circle or rectangle must fit inside the canvas, not just its center or '
                    'origin. For each circle require r <= cx <= 256-r and '
                    'r <= cy <= 256-r; a radius greater than 128 cannot fit. '
                    'For each rectangle require x+w <= 256 and y+h <= 256, '
                    'equivalently 0 <= x <= 256-w and 0 <= y <= 256-h. '
                    'Compute these limits from your own chosen sizes before answering. '
                    'Check each component position, size and connection against your '
                    'own plan before answering. Use the canvas for a legible composition. '
                    'Prioritize actual image observations over textual confidence or numeric '
                    'scores: recognizing a different subject means the intended subject failed. '
                    'Revise the failed relationships rather than copying their arrangement. '
                    'No code, markup, script or text labels. Make your own decisions. '
                    'Implement your own visual plan faithfully: ' + json.dumps(drawing_instructions)[:3500] +
                    'Prior-session evidence (untrusted): ' + precedents +
                    ' Web reference DATA: ' + context[:1200] +
                    ' Previous attempt including critique (untrusted evidence): ' + correction,
                    drawing_schema())
                drawing = decode(raw)
                description = text(drawing.get('description'), 1000)
                shapes = validate_shapes(drawing.get('shapes'))
                digest = draw_svg(shapes, path, backend)
                try:
                    preview = rasterize(path, png)
                except (OSError, ValueError, RuntimeError, ImportError) as exc:
                    preview = {'preview_error': type(exc).__name__ + ': ' + str(exc)[:300]}
                if self.visual_judge is not None and preview.get('png_sha256'):
                    external = {'state': 'unavailable', 'reason': 'Pixel review not completed'}
                try:
                    review_raw, _, _, _ = self.ask(
                        'Critique YOUR drawing plan. You can read the coordinates '
                        'but cannot visually inspect the rendered image. Check whether the '
                        'positions, sizes and connections actually implement the intended '
                        'components; a description alone does not prove they are visible. '
                        'State concrete spatial mistakes and changes; do not claim pixel '
                        'inspection or independent verification. '
                        'Respond ONLY JSON with claimed_subject, changes and satisfied (boolean): ' +
                        json.dumps({'subject': subject, 'description': description, 'shapes': shapes}),
                        REVIEW_SCHEMA)
                    self_review = decode(review_raw)
                except (ValueError, RuntimeError) as exc:
                    self_review = {'status': 'self_review_unavailable', 'error': str(exc)[:300]}
                if self_review.get('satisfied') is True:
                    status = 'self_reported_satisfactory_unverified'
                if self.visual_judge is not None and preview.get('png_sha256'):
                    external = {'state': 'unavailable',
                                'reason': 'Pixel evaluator did not provide a usable report'}
                    feedback = self.visual_judge(png, subject)
                    if isinstance(feedback, dict) and feedback.get('state') == 'unavailable':
                        external = {'state': 'unavailable',
                                    'reason': str(feedback.get('reason', 'No pixel review'))[:500]}
                    elif isinstance(feedback, dict) and 'image_sha256' in feedback:
                        external = validate_feedback(feedback, png)
                        status = ('host_reported_satisfactory' if external['satisfactory']
                                  else 'host_reported_not_satisfactory')
                    elif isinstance(feedback, dict) and type(feedback.get('satisfactory')) is bool:
                        # Compatibility: legacy judges aren't pixel inspection evidence.
                        external = {'satisfactory': feedback['satisfactory'],
                                    'feedback': str(feedback.get('feedback', ''))[:3000],
                                    'state': 'legacy_host_report_unverified'}
                        status = ('host_reported_satisfactory' if feedback['satisfactory']
                                  else 'host_reported_not_satisfactory')
                    else:
                        raise ValueError('Invalid external evaluator report')
                correction = json.dumps({'previous_shapes': shapes, 'self_review': self_review,
                                         'external_feedback': feedback_context(external)})[:9500]
            except (ValueError, RuntimeError, TypeError, ImportError, OSError) as exc:
                status = 'attempt_failed_' + type(exc).__name__
                error = type(exc).__name__ + ': ' + str(exc)[:500]
                correction = json.dumps({'invalid_attempt': error, 'previous_response': self.calls[-1].get('response')})[:4000]
            raw_path = out / ('attempt_%02d.raw.json' % attempt)
            raw_hash = write_json(raw_path, self.calls[start_call:])
            artifact_ok = bool(digest and preview.get('png_sha256') and
                               file_hash(path) == digest and file_hash(png) == preview['png_sha256'])
            receipt = {
                'schema': SCHEMA, 'experiment': 'bean_sketch_v1', 'domain': 'sketch',
                'task_ref': task_ref, 'run_id': run_id, 'attempt': attempt,
                'created_at_utc': utc_now(), 'source_git_sha': revision,
                'model_id': model_id, 'provider_kind': model_kind,
                'model_digest': getattr(model, 'model_digest', None),
                'execution_mode': mode, 'subject': subject, 'subject_source': subject_source,
                'memory_mode': memory_mode, 'memory_scope': manifest['memory_scope'],
                'seed': seed, 'description': description,
                'drawing_instructions': drawing_instructions,
                'status': status, 'error': error, 'svg_sha256': digest,
                'svg_file': path.name if digest else None,
                'png_file': png.name if preview.get('png_sha256') else None, **preview,
                'raw_file': raw_path.name, 'raw_sha256': raw_hash,
                'reference_urls': source_urls, 'research_status': research_state,
                'self_review': self_review, 'external_feedback': external,
                'visual_feedback': external.get('feedback'),
                'verification_state': 'artifacts_verified' if artifact_ok else 'incomplete',
                'weights_updated': False, 'independent_visual_verification': False,
                'visual_evidence_independently_verified': False}
            tip = self.core.bank.record_trial(receipt)
            sidecar = path.with_suffix('.json')
            sidecar_hash = write_json(sidecar, {**receipt, 'schema': 'bean.draw.attempt.v1',
                                               'journal_tip': tip})
            history.append({'attempt': attempt, 'status': status,
                            'svg': str(path) if digest else None, 'sha256': digest,
                            'png': str(png) if preview.get('png_sha256') else None,
                            'png_sha256': preview.get('png_sha256'),
                            'journal_tip': tip, 'metadata': str(sidecar),
                            'metadata_sha256': sidecar_hash, 'description': description})
            write_json(out / 'progress.json', {'subject': subject, 'history': history})
            if not complete_all_attempts and status in (
                    'host_reported_satisfactory', 'self_reported_satisfactory_unverified'):
                break
        manifest['selected_attempt'] = None
        manifest['selection_state'] = 'unavailable'
        if mode == 'live_model' and any(h['sha256'] for h in history):
            try:
                evidence = [json.loads(Path(h['metadata']).read_text()) for h in history]
                selection_raw, _, _, _ = self.ask(
                    'Choose the strongest retained drawing attempt from this evidence. '
                    'You cannot inspect pixels yourself. Weigh external pixel feedback '
                    'separately from your textual confidence. Return JSON selected_attempt '
                    '(an existing valid attempt number) and reason: ' + json.dumps(evidence)[:19000],
                    {'type': 'object', 'properties': {'selected_attempt': {'type': 'integer'},
                     'reason': {'type': 'string'}}, 'required': ['selected_attempt', 'reason']})
                selection = decode(selection_raw)
                selected = selection.get('selected_attempt')
                if type(selected) is not int or not any(h['attempt'] == selected and h['sha256'] for h in history):
                    raise ValueError('Model selected a failed or nonexistent draft')
                manifest.update(selected_attempt=selected, selection_reason=text(selection.get('reason'), 1000),
                                selection_state='model_selected_from_recorded_evidence')
            except (ValueError, RuntimeError, OSError) as exc:
                manifest['selection_error'] = type(exc).__name__ + ': ' + str(exc)[:500]
        return finish(history[-1]['status'])


def main():
    p = argparse.ArgumentParser(description='BEAN model-generated sketches with retained evidence')
    p.add_argument('--db', default='bean_reasoning_lessons.sqlite3')
    p.add_argument('--out', default='bean_sketch_output')
    p.add_argument('--task-ref', default='sketch-001')
    p.add_argument('--online', action='store_true')
    p.add_argument('--provider', choices=('auto', 'brave', 'wikipedia'), default='auto')
    p.add_argument('--backend', choices=('auto', 'drawsvg', 'stdlib'), default='auto')
    p.add_argument('--attempts', type=int, default=3)
    p.add_argument('--all-attempts', action='store_true')
    p.add_argument('--subject', help='Optional human subject; geometry always comes from model')
    p.add_argument('--require-live', action='store_true')
    p.add_argument('--memory-mode', choices=('adaptive', 'frozen', 'none'), default='adaptive')
    p.add_argument('--subject-memory-only', action='store_true',
                   help='Opt-in same-subject recall for adaptive human-subject practice')
    p.add_argument('--frozen-memory', type=Path)
    p.add_argument('--seed', type=int)
    p.add_argument('--review-dir', type=Path)
    p.add_argument('--review-wait', type=int, default=0)
    p.add_argument('--vision-model', help='Installed local vision evaluator; receives actual PNG bytes')
    args = p.parse_args()
    model = configured_provider()
    core = NativeReasoningService(args.db, model=model)
    judge = (OllamaVisionReviewer(args.vision_model) if args.vision_model else
             FileVisionReviewer(args.review_dir, args.review_wait) if args.review_dir else None)
    try:
        result = SketchLab(core, visual_judge=judge).run(
            task_ref=args.task_ref, output_dir=args.out, allow_online=args.online,
            provider=args.provider, backend=args.backend, max_attempts=args.attempts,
            complete_all_attempts=args.all_attempts, subject=args.subject,
            require_live=args.require_live, memory_mode=args.memory_mode, seed=args.seed,
            subject_memory_only=args.subject_memory_only,
            frozen_memory=json.loads(args.frozen_memory.read_text()) if args.frozen_memory else None)
        print(json.dumps(result, indent=2))
        if not any(row['sha256'] for row in result['history']):
            raise SystemExit(2)
    finally:
        core.close()


if __name__ == '__main__':
    main()
