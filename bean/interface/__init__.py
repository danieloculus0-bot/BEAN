"""BEAN Core Interface v1 (ASK / TELL / KNOW) — one persistent Core for every authorized application.

Python:  from bean.interface import BeanCore
HTTP:    python -m bean.interface serve        (POST /v1/ask, /v1/tell, /v1/know; GET /v1/health)
CLI:     python -m bean.interface ask|tell|know|trace|register-app ...
MCP:     integrations/chatgpt/server.py with BEAN_CORE_INTERFACE_ENABLED=1
Inbox:   bean_run.py registers core_ask / core_tell / core_know CommandInbox handlers
Schema:  bean/schemas/bean_core_interface_v1.json
"""
from .core import INTERFACE, VERSION, BeanCore, InterfaceError

__all__ = ["INTERFACE", "VERSION", "BeanCore", "InterfaceError"]
