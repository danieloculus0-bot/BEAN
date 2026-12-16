"""Dependency-free neural network for BEAN Core (Python standard library only).

Why this exists
---------------
BEAN's only neural learner before this module was the PyTorch SpongeDQN
(engineered 3-number Breakout state). Core itself is stdlib-only so it can run
on the Windows demo laptop, a Raspberry Pi or a Jetson without installing a
tensor framework. This module gives Core real gradient-trained function
approximation with the same portability.

Design
------
* ``SparseMLP``: a multilayer perceptron whose FIRST layer consumes sparse
  ``[(index, value), ...]`` inputs (hashed features). Only the rows for active
  features are read or updated, so a 4096-wide input costs the same as the
  ~10-40 features actually present.
* First-layer rows are generated deterministically from ``(seed, index)`` on
  first use, so a checkpoint only stores rows BEAN has actually touched and an
  untouched row restores bit-identically.
* Adam with lazy (sparse) moments for the first layer, global-norm gradient
  clipping and optional L2 decay on touched rows.
* Exact JSON round trip of all parameters and optimizer moments. Nonfinite
  values are rejected on load and after every update.

This is honest small-scale machine learning: weights are changed by gradients
computed from data. It is not a large language model and makes no claim about
general intelligence.
"""
from __future__ import annotations

import math
import random

SCHEMA = "bean.neural.sparse_mlp.v1"
ACTIVATIONS = ("leaky_relu", "tanh")
_LEAK = 0.01


def _finite_all(values):
    return all(type(v) is float and math.isfinite(v) for v in values)


class SparseMLP:
    """input(sparse) -> hidden... -> outputs (linear)."""

    def __init__(self, input_dim, outputs, *, hidden=(32,), seed=0, lr=0.003,
                 activation="leaky_relu", l2=0.0, clip=5.0, beta1=0.9,
                 beta2=0.999, eps=1e-8, row_init="gauss"):
        if type(input_dim) is not int or not 1 <= input_dim <= 1 << 24:
            raise ValueError("input_dim must be 1..16M")
        if type(outputs) is not int or not 1 <= outputs <= 4096:
            raise ValueError("outputs must be 1..4096")
        hidden = tuple(hidden)
        if not hidden or any(type(h) is not int or not 1 <= h <= 1024 for h in hidden):
            raise ValueError("hidden must be a nonempty tuple of 1..1024")
        if activation not in ACTIVATIONS:
            raise ValueError("unknown activation")
        if row_init not in ("gauss", "zero"):
            raise ValueError("row_init must be 'gauss' or 'zero'")
        # "zero": a feature never trained contributes exactly nothing, the
        # right prior when unseen features (new names) must not add noise.
        self.row_init = row_init
        for name, value in (("lr", lr), ("l2", l2), ("clip", clip)):
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(name + " must be finite and nonnegative")
        self.input_dim, self.outputs, self.hidden = input_dim, outputs, hidden
        self.seed, self.lr, self.activation = seed, float(lr), activation
        self.l2, self.clip = float(l2), float(clip)
        self.beta1, self.beta2, self.eps = beta1, beta2, eps
        self.t = 0  # Adam step count
        self.anchor = None  # optional consolidation anchor (see set_anchor)
        h0 = hidden[0]
        self._row_scale = math.sqrt(2.0 / 16.0) if activation == "leaky_relu" else math.sqrt(1.0 / 16.0)
        self.rows = {}                    # first layer: index -> [h0]
        self.b0 = [0.0] * h0
        sizes = list(hidden) + [outputs]
        rng = random.Random(f"bean-neural:{seed}:dense")
        self.W = []                       # dense layers: list of [in][out]
        self.b = []
        for fan_in, fan_out in zip(sizes[:-1], sizes[1:]):
            scale = math.sqrt((2.0 if activation == "leaky_relu" else 1.0) / fan_in)
            self.W.append([[rng.gauss(0.0, scale) for _ in range(fan_out)]
                           for _ in range(fan_in)])
            self.b.append([0.0] * fan_out)
        # Adam moments.
        self.m_rows, self.v_rows, self.t_rows = {}, {}, {}
        self.m_b0, self.v_b0 = [0.0] * h0, [0.0] * h0
        self.m_W = [[[0.0] * len(r) for r in w] for w in self.W]
        self.v_W = [[[0.0] * len(r) for r in w] for w in self.W]
        self.m_b = [[0.0] * len(x) for x in self.b]
        self.v_b = [[0.0] * len(x) for x in self.b]
        self.zero_grad()

    # ------------------------------------------------------------------ rows
    def _fresh_row(self, index):
        # Deterministic initial row. Cached (never persisted, never mutated)
        # because regenerating Gaussian rows dominates sparse inference cost.
        cache = self.__dict__.setdefault("_fresh_cache", {})
        row = cache.get(index)
        if row is None and self.row_init == "zero":
            row = cache[index] = (0.0,) * self.hidden[0]
        if row is None:
            if len(cache) > 100000:
                cache.clear()
            rng = random.Random(f"bean-neural:{self.seed}:row:{index}")
            row = cache[index] = tuple(rng.gauss(0.0, self._row_scale)
                                       for _ in range(self.hidden[0]))
        return row

    def _row(self, index):
        row = self.rows.get(index)
        if row is None:
            row = list(self._fresh_row(index))
            self.rows[index] = row
        return row

    def _peek_row(self, index):
        # Inference must not grow the stored parameter set.
        row = self.rows.get(index)
        return row if row is not None else self._fresh_row(index)

    # --------------------------------------------------------------- forward
    def _act(self, values):
        if self.activation == "tanh":
            return [math.tanh(v) for v in values]
        return [v if v > 0.0 else _LEAK * v for v in values]

    def _act_grad(self, pre, post, grad):
        if self.activation == "tanh":
            return [g * (1.0 - p * p) for g, p in zip(grad, post)]
        return [g if z > 0.0 else _LEAK * g for g, z in zip(grad, pre)]

    def _check_input(self, x):
        for item in x:
            if (not isinstance(item, (tuple, list)) or len(item) != 2
                    or type(item[0]) is not int or not 0 <= item[0] < self.input_dim
                    or type(item[1]) not in (int, float) or not math.isfinite(item[1])):
                raise ValueError("sparse input must be [(index, finite value), ...]")

    def forward(self, x, *, train=False):
        """Return (outputs, cache). ``train`` allows first-layer row creation."""
        self._check_input(x)
        get = self._row if train else self._peek_row
        pre = list(self.b0)
        for index, value in x:
            if value:
                row = get(index)
                pre = [a + value * w for a, w in zip(pre, row)]
        acts_pre, acts = [pre], [self._act(pre)]
        h = acts[0]
        for layer, (W, b) in enumerate(zip(self.W, self.b)):
            out = list(b)
            for hi, row in zip(h, W):
                if hi:
                    out = [o + hi * w for o, w in zip(out, row)]
            if layer < len(self.W) - 1:
                acts_pre.append(out)
                h = self._act(out)
                acts.append(h)
            else:
                h = out
        return h, (x, acts_pre, acts)

    def predict(self, x):
        return self.forward(x)[0]

    # -------------------------------------------------------------- backward
    def zero_grad(self):
        self.g_rows = {}
        self.g_b0 = [0.0] * self.hidden[0]
        self.g_W = [[[0.0] * len(r) for r in w] for w in self.W]
        self.g_b = [[0.0] * len(x) for x in self.b]
        self.g_count = 0

    def backward(self, cache, grad_out):
        """Accumulate dLoss/dparams for one example given dLoss/doutputs."""
        x, acts_pre, acts = cache
        if len(grad_out) != self.outputs or not all(
                type(g) in (int, float) and math.isfinite(g) for g in grad_out):
            raise ValueError("grad_out must be finite with one value per output")
        g = [float(v) for v in grad_out]
        for layer in range(len(self.W) - 1, -1, -1):
            h = acts[layer]
            W, gW, gb = self.W[layer], self.g_W[layer], self.g_b[layer]
            for j, gj in enumerate(g):
                gb[j] += gj
            dh = []
            for hi, row, grow in zip(h, W, gW):
                if hi:
                    for j, gj in enumerate(g):
                        grow[j] += hi * gj
                dh.append(sum(w * gj for w, gj in zip(row, g)))
            g = self._act_grad(acts_pre[layer], acts[layer], dh)
        for j, gj in enumerate(g):
            self.g_b0[j] += gj
        for index, value in x:
            if value:
                grow = self.g_rows.get(index)
                if grow is None:
                    self.g_rows[index] = [value * gj for gj in g]
                else:
                    for j, gj in enumerate(g):
                        grow[j] += value * gj
        self.g_count += 1

    def set_anchor(self, strength):
        """Penalize movement away from the current weights (no-forgetting replay).

        Adds strength * (w - w_anchor) to every gradient of a touched
        parameter; rows created later anchor to their deterministic initial
        values. ``strength=0`` removes the anchor.
        """
        if not strength:
            self.anchor = None
            return
        self.anchor = {"strength": float(strength),
                       "rows": {k: tuple(v) for k, v in self.rows.items()},
                       "b0": tuple(self.b0), "W": [[tuple(r) for r in w] for w in self.W],
                       "b": [tuple(x) for x in self.b]}

    def _apply_anchor(self):
        a, n = self.anchor, self.g_count
        lam = a["strength"] * n
        self.g_b0 = [g + lam * (w - w0) for g, w, w0 in zip(self.g_b0, self.b0, a["b0"])]
        for layer, (W, gW, W0) in enumerate(zip(self.W, self.g_W, a["W"])):
            for row, grow, row0 in zip(W, gW, W0):
                for j in range(len(grow)):
                    grow[j] += lam * (row[j] - row0[j])
        for b, gb, b0 in zip(self.b, self.g_b, a["b"]):
            for j in range(len(gb)):
                gb[j] += lam * (b[j] - b0[j])
        for index, grow in self.g_rows.items():
            row = self._row(index)
            row0 = a["rows"].get(index) or self._fresh_row(index)
            for j in range(len(grow)):
                grow[j] += lam * (row[j] - row0[j])

    def step(self):
        """Apply one Adam update with mean gradients; returns the grad norm."""
        if self.g_count == 0:
            return 0.0
        if self.anchor is not None:
            self._apply_anchor()
        scale = 1.0 / self.g_count
        sq = sum(v * v for r in self.g_rows.values() for v in r)
        sq += sum(v * v for v in self.g_b0)
        sq += sum(v * v for w in self.g_W for r in w for v in r)
        sq += sum(v * v for x in self.g_b for v in x)
        norm = math.sqrt(sq) * scale
        if not math.isfinite(norm):
            self.zero_grad()
            raise ValueError("nonfinite gradient rejected")
        if self.clip and norm > self.clip:
            scale *= self.clip / norm
        self.t += 1
        b1, b2, eps, lr = self.beta1, self.beta2, self.eps, self.lr

        def adam(params, grads, m, v, t):
            c1, c2 = 1.0 - b1 ** t, 1.0 - b2 ** t
            for i, gi in enumerate(grads):
                gi *= scale
                m[i] = b1 * m[i] + (1.0 - b1) * gi
                v[i] = b2 * v[i] + (1.0 - b2) * gi * gi
                params[i] -= lr * (m[i] / c1) / (math.sqrt(v[i] / c2) + eps)

        adam(self.b0, self.g_b0, self.m_b0, self.v_b0, self.t)
        for W, gW, mW, vW in zip(self.W, self.g_W, self.m_W, self.v_W):
            for row, grow, mrow, vrow in zip(W, gW, mW, vW):
                adam(row, grow, mrow, vrow, self.t)
        for b, gb, mb, vb in zip(self.b, self.g_b, self.m_b, self.v_b):
            adam(b, gb, mb, vb, self.t)
        h0 = self.hidden[0]
        for index, grow in self.g_rows.items():
            row = self._row(index)
            if self.l2:
                grow = [g + self.l2 * w * self.g_count for g, w in zip(grow, row)]
            m = self.m_rows.setdefault(index, [0.0] * h0)
            v = self.v_rows.setdefault(index, [0.0] * h0)
            # Lazy Adam: each row keeps its own bias-correction clock.
            t = self.t_rows.get(index, 0) + 1
            self.t_rows[index] = t
            adam(row, grow, m, v, t)
        touched = list(self.g_rows)
        self.zero_grad()
        for index in touched:
            if not _finite_all(self.rows[index]):
                raise ValueError("nonfinite weights after update")
        return norm

    # ---------------------------------------------------------- persistence
    def config(self):
        return {"input_dim": self.input_dim, "outputs": self.outputs,
                "hidden": list(self.hidden), "seed": self.seed, "lr": self.lr,
                "activation": self.activation, "l2": self.l2, "clip": self.clip,
                "row_init": self.row_init}

    def to_state(self, *, include_optimizer=True):
        state = {"schema": SCHEMA, "config": self.config(), "t": self.t,
                 "rows": {str(k): v for k, v in sorted(self.rows.items())},
                 "b0": self.b0, "W": self.W, "b": self.b}
        if include_optimizer:
            state["optimizer"] = {
                "m_rows": {str(k): v for k, v in sorted(self.m_rows.items())},
                "v_rows": {str(k): v for k, v in sorted(self.v_rows.items())},
                "t_rows": {str(k): v for k, v in sorted(self.t_rows.items())},
                "m_b0": self.m_b0, "v_b0": self.v_b0, "m_W": self.m_W,
                "v_W": self.v_W, "m_b": self.m_b, "v_b": self.v_b}
        return state

    @classmethod
    def from_state(cls, state):
        if not isinstance(state, dict) or state.get("schema") != SCHEMA:
            raise ValueError("not a BEAN sparse MLP state")
        cfg = state["config"]
        net = cls(cfg["input_dim"], cfg["outputs"], hidden=tuple(cfg["hidden"]),
                  seed=cfg["seed"], lr=cfg["lr"], activation=cfg["activation"],
                  l2=cfg["l2"], clip=cfg["clip"], row_init=cfg.get("row_init", "gauss"))

        def shaped(value, like, label):
            if isinstance(like, list) and like and isinstance(like[0], list):
                if not isinstance(value, list) or len(value) != len(like):
                    raise ValueError("shape mismatch in " + label)
                return [shaped(v, l, label) for v, l in zip(value, like)]
            if (not isinstance(value, list) or len(value) != len(like)
                    or not _finite_all(value)):
                raise ValueError("invalid values in " + label)
            return list(value)

        def rowmap(mapping, label):
            out = {}
            for key, row in mapping.items():
                index = int(key)
                if not 0 <= index < net.input_dim or str(index) != key:
                    raise ValueError("invalid row index in " + label)
                out[index] = shaped(row, net.b0, label)
            return out

        net.t = int(state["t"])
        net.rows = rowmap(state["rows"], "rows")
        net.b0 = shaped(state["b0"], net.b0, "b0")
        net.W = shaped(state["W"], net.W, "W")
        net.b = [shaped(v, l, "b") for v, l in zip(state["b"], net.b)]
        opt = state.get("optimizer")
        if opt is not None:
            net.m_rows = rowmap(opt["m_rows"], "m_rows")
            net.v_rows = rowmap(opt["v_rows"], "v_rows")
            net.t_rows = {int(k): int(v) for k, v in opt["t_rows"].items()}
            net.m_b0 = shaped(opt["m_b0"], net.b0, "m_b0")
            net.v_b0 = shaped(opt["v_b0"], net.b0, "v_b0")
            net.m_W = shaped(opt["m_W"], net.W, "m_W")
            net.v_W = shaped(opt["v_W"], net.W, "v_W")
            net.m_b = [shaped(v, l, "m_b") for v, l in zip(opt["m_b"], net.b)]
            net.v_b = [shaped(v, l, "v_b") for v, l in zip(opt["v_b"], net.b)]
        return net

    def clone(self):
        return SparseMLP.from_state(self.to_state())

    def copy_weights_from(self, other):
        """Target-network sync: copy parameters (not optimizer state)."""
        if other.config() != self.config():
            raise ValueError("network configuration mismatch")
        self.rows = {k: list(v) for k, v in other.rows.items()}
        self.b0 = list(other.b0)
        self.W = [[list(r) for r in w] for w in other.W]
        self.b = [list(x) for x in other.b]

    def parameter_count(self):
        dense = sum(len(w) * len(w[0]) for w in self.W) + sum(len(x) for x in self.b)
        return {"stored_first_layer_rows": len(self.rows),
                "first_layer_capacity": self.input_dim * self.hidden[0],
                "stored_parameters": len(self.rows) * self.hidden[0] + len(self.b0) + dense}


# --------------------------------------------------------------- loss helpers
def huber_grad(prediction, target, delta=1.0):
    """d/dprediction of the Huber loss (also returns the loss)."""
    err = prediction - target
    if abs(err) <= delta:
        return 0.5 * err * err, err
    return delta * (abs(err) - 0.5 * delta), delta * (1.0 if err > 0 else -1.0)


def sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def logistic_grad(score, label):
    """Binary cross-entropy on a logit; label in {0,1}. Returns (loss, dscore)."""
    p = sigmoid(score)
    p = min(max(p, 1e-12), 1.0 - 1e-12)
    loss = -(label * math.log(p) + (1 - label) * math.log(1.0 - p))
    return loss, p - label
