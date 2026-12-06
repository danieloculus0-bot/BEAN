# BEAN browser / agent installation branch
Windows installer launches the existing Python Core through a local browser workspace by default. The terminal is intentionally visible. Linux and Jetson run the same Python module. Install the official Codex CLI and run codex login on the host to authorize subscription-funded inference. Its session storage is separate from BEAN memory and ChatGPT website history.

## Memory migration
Stop the existing Core before switching the database writer. Identify and copy the canonical memory directory including SQLite sidecars and the audit journal outside the install tree. Use scripts/bean_backup.py to create and verify a snapshot bundle. The host selects an existing ~/bean_core_data/bean_memory.db, ~/bean_data/bean_memory.db or legacy desktop database; multiple candidates require an explicit BEAN_DB_PATH. No existing memory is deleted. A new installation without any candidate creates ~/bean_core_data/bean_memory.db. Check the path and event count in Core status.

## Windows
Run BEAN-Setup.exe and launch BEAN. Keep the console open. If the port is taken or DB invalid, launch BEAN.exe in a terminal for the actual error. Existing offline self-test and memory fixture flags remain available.

## Linux / Jetson
Run bash install/jetson_browser_install.sh from a trusted checkout. Then .venv/bin/python -m bean.runtime.browser_agent. This is the browser host, not yet the full robot tick loop. Do not run two Core writers against one database. ARM64 qualification is distinct from physical Jetson testing.

## Local API
Loopback API accepts Authorization: Bearer header and exact local Host. Set BEAN_LOCAL_API_TOKEN locally for a trusted connector. API routes: GET /api/status; POST /api/memory/remember, /api/memory/recall, /api/chat, /api/tasks, /api/task/status. Codex tasks run in a separate workspace using the supported CLI sandbox and can create/resume a provider session. Only observed completed responses are reported as completed. Session IDs persist; terminal task receipts are added to the canonical journal on retrieval. This is not an autonomous goal loop or live account qualification.

## Remaining integration
An authorized ChatGPT MCP tunnel or authenticated owner bridge is required for ChatGPT-to-BEAN calls; localhost is not directly accessible from a cloud conversation. GitHub contributor identity requires separate authorization and review. No account session, physical Jetson or owner database is available to CI.
