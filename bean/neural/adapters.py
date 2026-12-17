"""Let existing BEAN controllers read NeuralQ values without modification.

``SpongeIntuition`` expects a SpongeTD-like policy with ``actions``, ``key``
and a ``q`` mapping. ``IntuitionView`` presents NeuralQ predictions through
that interface, read-only, so tabular and neural learners can be compared
under the identical episodic controller.
"""
from __future__ import annotations

import json


class _QMapping:
    def __init__(self, q):
        self._q = q

    def get(self, key, default=None):
        return self._q.values(json.loads(key))

    def __contains__(self, key):
        return True


class IntuitionView:
    def __init__(self, neural_q):
        self.actions = neural_q.actions
        self.q = _QMapping(neural_q)

    @staticmethod
    def key(state):
        return json.dumps(state, sort_keys=True, separators=(",", ":"), allow_nan=False)
