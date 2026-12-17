# BEAN Core Interface v1 — ASK, TELL, KNOW

**One persistent BEAN for every authorized application.** AXIOM, EZ CAD, EZ CAM, EZ FEA, Claude, ChatGPT
and the Bridge all talk to the *same* Core:

* the Core SQLite store (event spine, world claims, Brain 0.13 hypotheses, Uncertainty Garden, wisdom,
  relationship trust, self-knowledge);
* the existing MethodSelector journal (the decision learner).

The interface adds no brain, memory or learner of its own. It connects the pieces that exist
([self-knowledge](BEAN_SELF_KNOWLEDGE.md), self-correction, analogy, patterns) to the outside world.
Interface id `bean.core/1`; JSON Schema `bean/schemas/bean_core_interface_v1.json`. Later 1.x versions may only
*add* fields. Removing or changing a field's meaning requires `bean.core/2`.

## The three operations

| Operation | The application says | BEAN answers |
|---|---|---|
| **ASK** | "Kind of task, situation, my options with costs (and `ask` = escalate to a person, with its cost), what success and failure are worth, optionally what this kind of task looks like." | A `decision_id`, its choice with estimated success and expected value, the alternatives, its **reasons**, and what it wants: **needs** (missing situation fields, a description of a new kind of task, grades when it escalated, an independent check when a belief is contradicted), **investigations** (open questions it is pursuing here) and **learning opportunities** (few outcomes so far; choosing partly to learn, and what that costs). |
| **TELL** | "For `decision_id`: it worked / it failed (or, after escalation, how each option *would* have done), judged by *source*, with evidence refs." | What it learned: the belief before → after, learner digests and journal tip, self-knowledge changes, actions taken (e.g. setting stale evidence aside, distrusting a wrong source). Then any follow-up requests. Later reports from other sources are kept, marked as agreeing or disagreeing. |
| **KNOW** | Nothing, a topic, or a `decision_id`. | Its **agenda** (decisions awaiting your outcome, open questions, patterns it has noticed about itself, which description features matter), its evidence-levelled **beliefs** about a topic, or the **trace** of one decision. |

**Every decision is traceable.** The decision id links:

* the situation, options and stakes;
* the prediction for every option;
* the choice (and whether it was exploring);
* the asking app and session;
* the outcome, feedback source, evidence and any later reports;
* the resulting learning;
* the `core.ask` / `core.tell` events;
* the learner's journal record.

All of it survives restarts and is readable from any process.

## Connect an application

```bash
python -m bean.interface --home ~/.bean_core register-app ez-fea   # prints a token ONCE; only its hash is stored
python -m bean.interface --home ~/.bean_core serve                  # http://127.0.0.1:8765 (loopback)
```

**Python, over HTTP.** `bean/interface/client.py` is stdlib-only and can be vendored:

```python
from bean.interface.client import BeanClient
bean = BeanClient("http://127.0.0.1:8765", token)
d = bean.ask(task_kind="ezfea.axial_bar.tapered", situation={"taper": "strong", "tolerance": "tight"},
             options={"coarse": 0.5, "medium": 1.0, "fine": 4.0, "ask": 3.0},
             stakes={"success": 10, "failure": -50}, description={"physics": "axial"})
# ... run the chosen method, check the result independently ...
bean.tell(decision_id=d["decision_id"], success=True, source="closed_form_check", evidence_refs=["job:42"])
bean.know()                                   # agenda;  bean.know(topic="axial");  bean.trace(d["decision_id"])
```

The other transports:

* **Python, in process:** `from bean.interface import BeanCore`, then `core.ask("ez-fea", ...)`. Use this
  for the host that owns the Core.
* **HTTP:** `POST /v1/ask`, `/v1/tell`, `/v1/know` (JSON), `GET /v1/decisions/<id>`, `GET /v1/health`, with
  `Authorization: Bearer <token>`. The token, not the body, decides which app is calling.
* **CLI:** `python -m bean.interface ask|tell --app ez-cam --json request.json` and `know` / `trace`. It uses
  the running server when `BEAN_CORE_URL` and `BEAN_CORE_TOKEN` are set; otherwise it opens the Core files
  directly (locked, shared).
* **MCP (Claude, ChatGPT):** the existing server `integrations/chatgpt/server.py` with
  `BEAN_CORE_INTERFACE_ENABLED=1` and `BEAN_MCP_APP_ID=claude`. It adds the tools `bean_ask`, `bean_tell` and
  `bean_know`. Point it at the running Core with `BEAN_CORE_URL` and `BEAN_CORE_TOKEN` (recommended), or at
  `BEAN_CORE_HOME`.
* **CommandInbox** (the file transport the Bridge and EZ-FEA already use): run `bean_run.py` with
  `BEAN_SELECTOR_DB`, `BEAN_SELF_CORRECTION=1` and `BEAN_CORE_INTERFACE=1`. Drop `core_ask` / `core_tell` /
  `core_know` with `from` set to the app name. The answer appears in `<inbox>/replies/<request>.json`. File
  access is the trust boundary here, so only registered app names are accepted.

## One Core, many processes

* Run **one** server per Core home and let applications use HTTP, MCP or the CLI-to-server path.
* If several processes open the same Core files anyway, writes take a cross-process lock, and a process
  reloads the learner when another has changed it (tested).
* BEAN's SQLite connections are per thread, so the HTTP server and the local MCP mode handle requests on a
  single thread. Decisions are serialized either way.

## What is proven, and what is not

* **[Lab049](../experiments/core_interface/evidence/README.md), pre-registered:** EZ-FEA's real axial-bar
  solver, with outcomes judged by a closed-form check.
  * BEAN learned which mesh to use for which taper and tolerance, and when to escalate to an engineer.
  * After a server restart it beat a cold Core in 10/10 seeds and accepted no more wrong analyses.
  * Every earlier decision stayed traceable from the new process.
  * A second app (`claude`) got the learned answer.
* **Tested transports:** Python, HTTP (separate server process), CLI (separate processes), MCP tool functions
  and CommandInbox (two `bean_run.py` sessions).
* **Not yet:** AXIOM, EZ CAD and EZ CAM clients (their repositories are not changed here). Live MCP traffic from
  Claude or ChatGPT clients. Non-loopback deployment (it would need TLS and rate limits). Any real job stream.
  BEAN chooses among options an application offers. It does not run engineering tools, and it never marks its
  own results correct.
