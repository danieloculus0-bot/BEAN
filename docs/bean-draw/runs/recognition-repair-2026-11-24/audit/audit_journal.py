"""Read-only audit of the recovered, bounded public drawing journal.

No providers, network, or primary Core database are opened. The only output is
the explicitly requested local audit report.
"""
from __future__ import annotations

import argparse
import ast
import tempfile
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--repo', type=Path, required=True)
parser.add_argument('--original', type=Path, required=True)
parser.add_argument('--report', type=Path, required=True)
args = parser.parse_args()
args.repo = args.repo.resolve()
args.original = args.original.resolve()
args.report = args.report.resolve()
args.report.parent.mkdir(parents=True, exist_ok=True)
ROOT = args.report.parent
scratch = tempfile.TemporaryDirectory(prefix='journal-replay-', dir=ROOT)
SCRATCH = Path(scratch.name)
REPO = args.repo
EXPORT = args.original
PILOT = REPO / 'docs/bean-draw/runs/vps-pilot-2026-11-24'
SOURCE = 'e2249f55d951ac1eea352c40621618ada33ad370'
PILOT_ID = '797a888c-4a33-4384-abcf-02ff43b11e4b'
REPAIR_ID = '3a81dc17-074c-4dc1-b89a-c557f56ec362'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def blob(path):
    return subprocess.check_output(['git', 'show', SOURCE + ':' + path], cwd=REPO)


def bounded_gzip(path):
    with gzip.open(path, 'rb') as stream:
        data = stream.read(4 * 1024 * 1024 + 1)
    assert len(data) <= 4 * 1024 * 1024
    assert data.startswith(b'SQLite format 3\x00')
    return data


def rows_from_file(path):
    with sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True) as db:
        db.row_factory = sqlite3.Row
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        schema = [dict(x) for x in db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')]
        assert {x['name'] for x in schema} == {
            'attempts', 'sqlite_autoindex_attempts_1', 'sqlite_sequence'}
        assert db.execute('SELECT name,seq FROM sqlite_sequence').fetchall()[0]['seq'] == 7
        rows = [dict(x) for x in db.execute('SELECT * FROM attempts ORDER BY id')]
    return rows, schema


compressed = EXPORT / 'drawing-journal.sqlite3.gz'
uncompressed = bounded_gzip(compressed)
dbpath = SCRATCH / 'bounded-journal.sqlite3'
dbpath.write_bytes(uncompressed)
rows, schema = rows_from_file(dbpath)
assert len(rows) == 7
prior = 'GENESIS'
events = []
for number, row in enumerate(rows, 1):
    payload = json.loads(row['payload'])
    assert row['id'] == number and row['iteration'] == number
    assert row['objective'] == payload['objective'] == 'lab026'
    assert payload['iteration'] == number
    assert row['payload'].encode() == canonical(payload)
    expected = digest(canonical({'previous': prior, 'payload': payload}))
    assert row['previous_digest'] == prior and row['entry_digest'] == expected
    assert payload['kind'] == 'trial'
    assert set(payload) == {'schema', 'kind', 'data', 'objective', 'iteration'}
    data = payload['data']
    assert data['domain'] == 'sketch'
    assert data['subject'] == 'A Sunset Over a Quiet Beach'
    assert data['weights_updated'] is False
    if number <= 3:
        assert data['run_id'] == PILOT_ID
        assert data['task_ref'] == 'contabo-pilot-20261124'
        folder = PILOT / 'original/artifacts'
    else:
        assert data['run_id'] == REPAIR_ID
        assert data['task_ref'] == 'contabo-recognition-repair-20261124'
        folder = EXPORT / 'artifacts'
    completion = number in (3, 7)
    assert data['experiment'] == ('bean_sketch_run_v1' if completion else 'bean_sketch_v1')
    sidecar = folder / ('run.json' if completion else 'attempt_%02d.json' % data['attempt'])
    original = json.loads(sidecar.read_text())
    assert original.pop('journal_tip') == row['entry_digest']
    original['schema'] = data['schema']
    if completion:
        original.update(experiment='bean_sketch_run_v1', domain='sketch')
    assert original == data, (number, sorted(set(original) ^ set(data)))
    events.append({
        'journal_id': number,
        'kind': 'trial',
        'run_id': data['run_id'],
        'task_ref': data['task_ref'],
        'experiment': data['experiment'],
        'attempt': data.get('attempt'),
        'journal_tip': row['entry_digest'],
        'source_git_sha': data['source_git_sha'],
        'receipt': str(sidecar.relative_to(PILOT) if number <= 3 else sidecar.relative_to(EXPORT)),
        'receipt_sha256': digest(sidecar.read_bytes()),
        'exact_payload_match': True,
    })
    prior = expected

# Confirm that the original public pilot journal is precisely the first three
# rows of the recovered seven-event journal. Never mutate either source.
pilot_uncompressed = bounded_gzip(PILOT / 'journal-followup/drawing-journal.sqlite3.gz')
pilot_path = SCRATCH / 'pilot-journal-compare.sqlite3'
pilot_path.write_bytes(pilot_uncompressed)
with sqlite3.connect(pilot_path.as_uri() + '?mode=ro&immutable=1', uri=True) as db:
    db.row_factory = sqlite3.Row
    pilot_rows = [dict(x) for x in db.execute('SELECT * FROM attempts ORDER BY id')]
assert pilot_rows == rows[:3]

# Reuse only the one pure bounded-context function from the pinned source.
sketch_source = blob('bean/creativity/sketch_lab.py')
tree = ast.parse(sketch_source)
function = next(node for node in tree.body
                if isinstance(node, ast.FunctionDef) and node.name == 'drawing_memory_context')
namespace = {'json': json, 'math': math}
exec(compile(ast.Module(body=[function], type_ignores=[]), '<pinned drawing_memory_context>', 'exec'), namespace)
pilot_trials = [json.loads(row['payload'])['data'] for row in rows[:2]]
context = namespace['drawing_memory_context'](pilot_trials)
repair_run = json.loads((EXPORT / 'artifacts/run.json').read_text())
assert json.loads(context) == repair_run['memory_context_records']
assert digest(context.encode()) == repair_run['memory_context_sha256']

report = {
    'schema': 'bean.draw.recognition_repair.journal_local_audit.v1',
    'observed_at_utc': datetime.now(timezone.utc).isoformat(),
    'source_git_sha': SOURCE,
    'scope': 'Only the recovered bounded drawing journal and preserved drawing receipts; no host or primary Core database access',
    'independently_authenticated': False,
    'compressed_sha256': digest(compressed.read_bytes()),
    'uncompressed_sha256': digest(uncompressed),
    'uncompressed_bytes': len(uncompressed),
    'sqlite_integrity_check': 'ok',
    'sqlite_open_mode': 'ro&immutable=1',
    'database_schema': schema,
    'events': events,
    'event_count': 7,
    'draft_count': 5,
    'completion_count': 2,
    'sha_chain_verified': True,
    'canonical_payload_bytes_verified': True,
    'journal_tip': prior,
    'pilot_first_three_rows_identical_to_existing_public_journal': True,
    'all_seven_receipt_payloads_exact': True,
    'recognition_repair': {
        'run_id': REPAIR_ID,
        'draft_events': 3,
        'completion_events': 1,
        'retained_context_records': len(json.loads(context)),
        'retained_context_sha256': digest(context.encode()),
        'retained_context_rebuilt_exactly_from_prior_pilot_trials': True,
    },
    'verification_source_files': {path: digest(blob(path)) for path in (
        'bean/optimization/autodev.py', 'bean/learning/experimental.py',
        'bean/creativity/sketch_lab.py')},
    'primary_private_database_used': False,
    'new_provider_call_made': False,
    'weights_updated': False,
    'learning_improvement_verified': False,
}
args.report.write_text(json.dumps(report, sort_keys=True, indent=2) + '\n')
print(json.dumps({key: report[key] for key in (
    'event_count', 'draft_count', 'completion_count', 'sha_chain_verified',
    'all_seven_receipt_payloads_exact',
    'pilot_first_three_rows_identical_to_existing_public_journal',
    'compressed_sha256', 'uncompressed_sha256')}, indent=2))

scratch.cleanup()
