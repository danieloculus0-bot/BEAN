"""The portfolio as BEAN's toolbox, registered through the same interface as NativeOrchestrator.

Programs join only through their published ``axiom-capability/1`` manifest
(``<package>.agent.manifest()`` + ``execute(request)``). Only ``read``-effect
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

# program id, importable agent module, what it is
PORTFOLIO = (
    ("ez-cad", "ezcad.agent", "parametric CAD"),
    ("ez-cam", "ezcam.agent", "manufacturing process planning"),
    ("ez-fea", "ezfea.agent", "finite-element analysis"),
    ("ezstimate", "ezstimate.agent", "estimating"),
    ("ez-fair", "ez_fair.agent", "first-article inspection"),
    ("ez-ppap", "ez_ppap.agent", "PPAP documentation"),
    ("ez-office", "ez_office.agent", "office documents"),
)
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


def register_ecosystem_tools(host) -> list[dict]:
    """Register every installed program's read-only manifest operations on ``host``.

    Returns one coverage row per portfolio program: integrated (with tool names)
    or disconnected (with the reason).
    """
    coverage = []
    for program, module_name, role in PORTFOLIO:
        row = {"program": program, "role": role, "tools": []}
        try:
            module = importlib.import_module(module_name)
            manifest = _manifest_for(module)
        except ModuleNotFoundError as exc:
            missing = exc.name or module_name
            package = module_name.split(".")[0]
            if missing == package:
                reason = "not installed in this environment"
            elif missing == module_name:
                reason = f"installed, but has no {module_name} manifest module yet"
            else:
                reason = f"dependency missing: {missing}"
            row.update(status="disconnected", reason=reason)
            coverage.append(row)
            continue
        except (ImportError, AttributeError) as exc:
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
