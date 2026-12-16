"""NeuralQ: stdlib deep Q-learning that generalizes across unseen states.

SpongeTD (tabular) keeps one row per exact state; an unseen state starts at
zero. NeuralQ shares weights across hashed state features, so experience in
one state changes predictions for *similar* states it has never visited.

Mechanics follow the existing SpongeDQN (replay, target network, Huber loss,
Adam) plus double-DQN targets and legal-action masking. No PyTorch required.
"""
from __future__ import annotations

from collections import deque
import math
import random

from bean.neural.features import FeatureHasher
from bean.neural.nn import SparseMLP, huber_grad

SCHEMA = "bean.neural.q.v1"


class NeuralQ:
    def __init__(self, actions, *, dim=2048, hidden=(32,), lr=0.002, gamma=0.95,
                 epsilon=0.1, replay=4000, batch=16, train_every=2,
                 target_sync=300, double=True, seed=0, salt="bean-q"):
        actions = tuple(actions)
        if not actions or len(set(actions)) != len(actions) or not all(
                isinstance(a, str) and a for a in actions):
            raise ValueError("invalid action set")
        if not (0 <= gamma <= 1 and 0 <= epsilon <= 1):
            raise ValueError("invalid learner parameters")
        if type(batch) is not int or not 1 <= batch <= 512:
            raise ValueError("batch must be 1..512")
        self.actions = actions
        self.gamma, self.epsilon = float(gamma), float(epsilon)
        self.batch, self.train_every = batch, max(1, int(train_every))
        self.target_sync, self.double = max(1, int(target_sync)), bool(double)
        # Separate streams: exploration must not perturb training sampling,
        # so replaying the same transitions reproduces the same weights.
        self.rng = random.Random(f"bean-neural-q:{seed}")
        self.train_rng = random.Random(f"bean-neural-q:{seed}:train")
        self.hasher = FeatureHasher(dim, salt=salt)
        self.net = SparseMLP(dim, len(actions), hidden=hidden, seed=seed, lr=lr)
        self.target = self.net.clone()
        self.replay = deque(maxlen=int(replay))
        self.steps = 0          # transitions observed
        self.updates = 0        # gradient steps taken
        self.last_loss = None

    # ------------------------------------------------------------ inference
    def encode(self, state):
        return self.hasher.encode(state)

    def values(self, state, *, features=None):
        return self.net.predict(features if features is not None else self.encode(state))

    def _legal(self, legal):
        if legal is None:
            return list(range(len(self.actions)))
        idx = [self.actions.index(a) if isinstance(a, str) else a for a in legal]
        if not idx or any(type(i) is not int or not 0 <= i < len(self.actions) for i in idx):
            raise ValueError("invalid legal actions")
        return idx

    def choose(self, state, *, legal=None, explore=True):
        legal = self._legal(legal)
        if explore and self.rng.random() < self.epsilon:
            return self.rng.choice(legal)
        q = self.values(state)
        best = max(q[i] for i in legal)
        return self.rng.choice([i for i in legal if q[i] == best])

    # ------------------------------------------------------------- learning
    def observe(self, state, action, reward, next_state, done, *, legal_next=None,
                learn=True):
        if type(action) is not int or not 0 <= action < len(self.actions):
            raise ValueError("invalid action index")
        if type(done) is not bool or type(reward) not in (int, float) or not math.isfinite(reward):
            raise ValueError("invalid transition")
        if not done and next_state is None:
            raise ValueError("nonterminal transition requires next state")
        item = (self.encode(state), action, float(reward),
                None if done else self.encode(next_state), done,
                None if done else tuple(self._legal(legal_next)))
        self.replay.append(item)
        self.steps += 1
        if learn and len(self.replay) >= self.batch and self.steps % self.train_every == 0:
            self.train_batch()

    def _target(self, item):
        _, _, reward, nxt, done, legal = item
        if done:
            return reward
        tq = self.target.predict(nxt)
        if self.double:
            oq = self.net.predict(nxt)
            best = max(legal, key=lambda i: oq[i])
            return reward + self.gamma * tq[best]
        return reward + self.gamma * max(tq[i] for i in legal)

    def train_batch(self, items=None):
        if items is None:
            items = (self.train_rng.sample(self.replay, self.batch)
                     if len(self.replay) >= self.batch else list(self.replay))
        if not items:
            return None
        total = 0.0
        self.net.zero_grad()
        for item in items:
            target = self._target(item)
            out, cache = self.net.forward(item[0], train=True)
            loss, g = huber_grad(out[item[1]], target)
            grad = [0.0] * len(self.actions)
            grad[item[1]] = g
            self.net.backward(cache, grad)
            total += loss
        self.net.step()
        self.updates += 1
        if self.updates % self.target_sync == 0:
            self.target.copy_weights_from(self.net)
        self.last_loss = total / len(items)
        return self.last_loss

    def digest(self):
        """SHA-256 of online + target weights (what determines decisions)."""
        import hashlib
        import json
        body = {"net": self.net.to_state(include_optimizer=False),
                "target": self.target.to_state(include_optimizer=False)}
        return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                         allow_nan=False).encode()).hexdigest()

    # ---------------------------------------------------------- persistence
    def to_state(self, *, include_replay=False):
        state = {"schema": SCHEMA, "actions": list(self.actions),
                 "gamma": self.gamma, "epsilon": self.epsilon, "batch": self.batch,
                 "train_every": self.train_every, "target_sync": self.target_sync,
                 "double": self.double, "hasher": self.hasher.config(),
                 "steps": self.steps, "updates": self.updates,
                 "net": self.net.to_state(), "target": self.target.to_state(include_optimizer=False)}
        if include_replay:
            state["replay"] = [[list(map(list, s)), a, r,
                                None if n is None else list(map(list, n)), d,
                                None if l is None else list(l)]
                               for s, a, r, n, d, l in self.replay]
        return state

    @classmethod
    def from_state(cls, state, *, seed=0):
        if not isinstance(state, dict) or state.get("schema") != SCHEMA:
            raise ValueError("not a NeuralQ state")
        net = SparseMLP.from_state(state["net"])
        q = cls(state["actions"], dim=state["hasher"]["dim"], hidden=net.hidden,
                lr=net.lr, gamma=state["gamma"], epsilon=state["epsilon"],
                batch=state["batch"], train_every=state["train_every"],
                target_sync=state["target_sync"], double=state["double"],
                seed=seed, salt=state["hasher"]["salt"])
        q.net = net
        q.target = SparseMLP.from_state(state["target"])
        q.steps, q.updates = int(state["steps"]), int(state["updates"])
        for s, a, r, n, d, l in state.get("replay", []):
            q.replay.append(([tuple(x) for x in s], a, r,
                             None if n is None else [tuple(x) for x in n], d,
                             None if l is None else tuple(l)))
        return q
