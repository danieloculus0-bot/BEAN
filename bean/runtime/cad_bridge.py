"""Bounded local EZ-CAD bridge. No network, shell, or caller-selected executable."""
import json
import os
from pathlib import Path
import subprocess

CAD_PYTHON = Path("/opt/bean-cad/current/.venv/bin/python")
OPS = {"inspect", "verify", "interference", "motion_scan", "gear_dimensions", "gear_pair", "fourbar", "inverse_kinematics", "motion_sequence", "swept_envelope", "sheet_inspect", "spatial_status", "spatial_inspect"}
MAX_BYTES = 4_000_000

def cad_reason(args, task_ref=None):
    if not isinstance(args, dict) or set(args) - {"operation","model","expect","volume_tolerance_mm3","driver","start","end","samples","gear","mate","parameters"}:
        raise ValueError("Unsupported CAD arguments")
    operation = args.get("operation","inspect")
    if operation not in OPS:
        raise ValueError("Unsupported CAD operation")
    request = json.dumps({"version":1,**args},allow_nan=False,separators=(",",":")).encode()
    if len(request) > MAX_BYTES:
        raise ValueError("CAD request exceeds 4 MB")
    if not CAD_PYTHON.is_file() or not os.access(CAD_PYTHON,os.X_OK):
        return {"status":"failed","error":"Local EZ-CAD runtime is not installed"}
    try:
        r = subprocess.run([str(CAD_PYTHON),"-I","-m","ezcad.agent"],input=request,
                           capture_output=True,timeout=45,check=False,cwd="/tmp")
        if len(r.stdout)>MAX_BYTES:
            raise ValueError("CAD response exceeds 4 MB")
        result=json.loads(r.stdout)
        if not isinstance(result,dict) or not result.get("ok") or r.returncode not in (0,2):
            return {"status":"failed","error":str(result.get("error","CAD execution failed"))[:500]}
        if result.get("operation")!=operation or result.get("version")!=1:
            raise ValueError("CAD response contract mismatch")
        passed=r.returncode==0 and result.get("passed",True) is True
        return {**result,"status":"success" if passed else "failed","independently_validated":False}
    except (OSError,subprocess.TimeoutExpired,ValueError) as exc:
        return {"status":"failed","error":str(exc)[:500]}

def register_cad(orchestrator):
    if CAD_PYTHON.is_file() and os.access(CAD_PYTHON,os.X_OK):
        from bean.runtime.engineering_resources import EngineeringAdmission
        orchestrator.cycle.register_admission('cad_reason', EngineeringAdmission().check)
        orchestrator.register("cad_reason",
            "Exact local CAD geometry: {operation:inspect|verify|interference|motion_scan|gear_dimensions|gear_pair|fourbar|inverse_kinematics|motion_sequence|swept_envelope|sheet_inspect|spatial_status|spatial_inspect,model:{version:1,features:[...]},"
            "expect?:{volume_mm3|area_mm2|bounds_mm|solid_count:{value:number or array,tolerance:number}},"
            "volume_tolerance_mm3?:number,driver?:component_id,start?:number,end?:number,samples?:integer,gear?:object,mate?:object,parameters?:object}. Model features are ordered native EZ-CAD sketch/extrude/revolve/sweep/loft/"
            "hole/pattern/mirror/sheet_metal/component operations; dimensions mm. Returns geometric properties and "
            "explicit pass/fail, not engineering approval. spatial_inspect accepts parameters:{capture_id:str} only; spatial_status requires no model. Heavy reconstruction is not enabled.",cad_reason)
