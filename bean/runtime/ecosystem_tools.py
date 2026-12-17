"""The portfolio as BEAN's toolbox, registered through the same interface as NativeOrchestrator.

Programs join only through their published ``axiom-capability/1`` manifest
(``manifest()`` + ``execute(request)``, found in the program's own module; programs name
that module differently, so each has an ordered list of candidates). Only ``read``-effect
operations are registered; anything that writes files or acts outside the
program stays with a person. A program without a manifest, or whose
dependencies are not installed, is reported as disconnected with the reason,
never stubbed.

``ToolRegistry`` has the same ``register``/``tools`` interface as
``NativeOrchestrator`` so the experience cycle can run with or without the
model-planned GoalCycle; ``register_ecosystem_tools`` works on either.
"""
from __future__ import annotations

import importlib
import importlib.util

import json
import os
import subprocess

# program id, candidate modules (first importable one with execute() wins), what it is.
# Module names are the ones each program actually ships; an earlier version of this
# table guessed ``ezstimate.agent`` and ``ez_fair.agent``, which exist nowhere, and so
# reported both programs as missing a manifest they had.
PORTFOLIO = (
    ("ez-cad", ("ezcad.agent",), "parametric CAD"),
    ("ez-cam", ("ezcam.agent",), "manufacturing process planning"),
    ("ez-fea", ("ezfea.agent",), "finite-element analysis"),
    ("ezstimate", ("ezstimate.capabilities", "ezstimate.agent"), "estimating"),
    ("ez-fair", ("ezfair_capabilities",), "first-article inspection"),
    ("pm-tracker", ("pm_capabilities",), "preventive maintenance records"),
    ("ez-ppap", ("ez_ppap.agent",), "PPAP documentation"),
    ("ez-office", ("ez_office.agent",), "office documents"),
)
# A program whose in-process import fails (e.g. EZ-FAIR's engine imports tkinter) can still be
# reached through the CLI transport its manifest declares, with an interpreter that has its
# dependencies. Configure with BEAN_TOOL_CLI='{"ez-fair": {"python": "...", "cwd": "...",
# "module": "ezfair_capabilities"}}'. Nothing is assumed when it is unset.
CLI_ENV = "BEAN_TOOL_CLI"
NOT_MANIFEST_PROGRAMS = {
    "axiom": "integrated through bean.integration.axiom_experience (learning contract), not a tool manifest",
    "ez-methods": "part of AXIOM (routing); reached through the AXIOM adapter",
}


class ToolRegistry:
    """Same registration surface as NativeOrchestrator, without model planning."""

    def __init__(self):
        self.tools = {}

    def register(self, name, description, handler):
        if name in self.tools or not callable(handler):
            raise ValueError("duplicate or noncallable tool")
        self.tools[name] = (description, handler)

    def call(self, name, args, task_ref="direct"):
        if name not in self.tools:
            raise KeyError(f"tool {name} is not registered")
        return self.tools[name][1](args, task_ref)


def _manifest_for(module):
    if hasattr(module, "manifest"):
        return module.manifest()
    caps = importlib.import_module(module.__name__.rsplit(".", 1)[0] + ".capabilities")
    return caps.manifest()


class CliProgram:
    """A program reached through its manifest's declared CLI transport (``--capabilities`` / stdin JSON)."""

    def __init__(self, program: str, python: str, cwd: str, module: str, timeout: float = 300):
        self.__name__ = f"cli:{program}"
        self.program, self.python, self.cwd, self.module, self.timeout = program, python, cwd, module, timeout

    def manifest(self) -> dict:
        out = subprocess.run([self.python, "-m", self.module, "--capabilities"], cwd=self.cwd,
                             capture_output=True, text=True, timeout=self.timeout)
        if out.returncode != 0:
            raise ImportError(f"{self.program} CLI manifest failed: {out.stderr.strip()[-200:]}")
        return json.loads(out.stdout)

    def execute(self, request: dict) -> dict:
        out = subprocess.run([self.python, "-m", self.module], cwd=self.cwd, input=json.dumps(request),
                             capture_output=True, text=True, timeout=self.timeout)
        try:
            receipt = json.loads(out.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"{self.program} CLI returned no receipt: {out.stderr.strip()[-300:]}") from None
        if not receipt.pop("ok", False):
            raise ValueError(receipt.get("error") or f"{self.program} CLI reported failure")
        return receipt


def _cli_config() -> dict:
    raw = os.environ.get(CLI_ENV)
    return json.loads(raw) if raw else {}


def _import_program(modules: tuple) -> object:
    """First candidate module that imports and has execute(); re-raise the most informative failure."""
    first_error = None
    for name in modules:
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            # a dependency failure is more informative than "this candidate name does not exist"
            if first_error is None or (exc.name not in modules and first_error.name in modules):
                first_error = exc
            continue
        if hasattr(module, "execute"):
            return module
    raise first_error or ModuleNotFoundError(modules[0], name=modules[0])


def register_ecosystem_tools(host) -> list[dict]:
    """Register every installed program's read-only manifest operations on ``host``.

    Returns one coverage row per portfolio program: integrated (with tool names)
    or disconnected (with the reason).
    """
    coverage = []
    try:
        cli = _cli_config()
    except (ValueError, TypeError) as exc:
        cli = {}
        coverage.append({"program": CLI_ENV, "role": "configuration", "tools": [], "status": "disconnected",
                         "reason": f"{CLI_ENV} is not valid JSON ({type(exc).__name__}); CLI transports ignored"})
    for program, modules, role in PORTFOLIO:
        row = {"program": program, "role": role, "tools": [], "transport": "python"}
        try:
            try:
                module = _import_program(modules)
            except ModuleNotFoundError:
                if program not in cli:
                    raise
                module, row["transport"] = CliProgram(program, **cli[program]), "cli"
            manifest = _manifest_for(module)
        except ModuleNotFoundError as exc:
            missing = exc.name or modules[0]
            packages = {m.split(".")[0] for m in modules}
            if missing in packages and importlib.util.find_spec(missing) is None:
                reason = "not installed in this environment"
            elif missing in modules:
                reason = f"installed, but publishes no manifest module ({' or '.join(modules)}) yet"
            else:
                reason = f"dependency missing: {missing}"
            row.update(status="disconnected", reason=reason)
            coverage.append(row)
            continue
        except (ImportError, AttributeError, OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            # one unreachable program (bad CLI path, timeout, non-JSON manifest) never hides the others
            row.update(status="disconnected", reason=f"no usable axiom-capability manifest ({type(exc).__name__})")
            coverage.append(row)
            continue
        if manifest.get("contract") != "axiom-capability/1" or not hasattr(module, "execute"):
            row.update(status="disconnected", reason="manifest is not axiom-capability/1 or has no execute()")
            coverage.append(row)
            continue
        for op in manifest["operations"]:
            if op.get("effect") != "read":
                continue
            name = f"{program}.{op['id']}"

            def handler(args, task_ref, _op=op["id"], _module=module):
                return _module.execute({"version": 1, "operation": _op, **(args or {})})

            handler.effect, handler.program = op["effect"], program

            host.register(name, f"[{program}] {op['summary']}", handler)
            row["tools"].append(name)
        row.update(status="integrated" if row["tools"] else "disconnected",
                   reason=None if row["tools"] else "manifest declares no read-only operations",
                   version=manifest["program"].get("version"))
        coverage.append(row)
    for program, why in NOT_MANIFEST_PROGRAMS.items():
        coverage.append({"program": program, "role": "operations hub" if program == "axiom" else "routing",
                         "tools": [], "status": "integrated (adapter)", "reason": why})
    return coverage
