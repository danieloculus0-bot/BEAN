# BEAN browser / agent installation branch
Windows installer launches the existing Python Core through a local browser workspace by default. The terminal is intentionally visible. Linux and Jetson run the same Python module. Run BEAN.exe --setup-codex in a terminal (Linux: python -m bean.runtime.codex_setup) to install the official Codex CLI when npm is available and authorize your ChatGPT account. Alternatively use the official Codex installer and codex login. Its session storage is separate from BEAN memory and ChatGPT website history.

## Memory migration
Stop the existing Core before switching the database writer. Identify and copy the canonical memory directory including SQLite sidecars and the audit journal outside the install tree. Use scripts/bean_backup.py to create and verify a snapshot bundle. The host selects an existing ~/bean_core_data/bean_memory.db, ~/bean_data/bean_memory.db or legacy desktop database; multiple candidates require an explicit BEAN_DB_PATH. No existing memory is deleted. A new installation without any candidate creates ~/bean_core_data/bean_memory.db. Check the path and event count in Core status.

## Windows
Run BEAN-Setup.exe and launch BEAN. Keep the console open. If the port is taken or DB invalid, launch BEAN.exe in a terminal for the actual error. Existing offline self-test and memory fixture flags remain available.

## Linux / Jetson
Run bash install/jetson_browser_install.sh from a trusted checkout. Then .venv/bin/python -m bean.runtime.browser_agent. This is the browser host, not yet the full robot tick loop. Do not run two Core writers against one database. ARM64 qualification is distinct from physical Jetson testing.

## Local API
Loopback API accepts Authorization: Bearer header and exact local Host. Set BEAN_LOCAL_API_TOKEN locally for a trusted connector. API routes: GET /api/status; POST /api/memory/remember, /api/memory/recall, /api/chat, /api/tasks, /api/task/status. Codex tasks run in a separate workspace using the supported CLI sandbox and can create/resume a provider session. Only observed completed responses are reported as completed. Session IDs persist; terminal task receipts are added to the canonical journal on retrieval. This is not an autonomous goal loop or live account qualification.

## Bidirectional access
Start the workspace, then run BEAN.exe --mcp (Linux: python -m bean.runtime.browser_agent_mcp) in another terminal. The MCP bridge calls the actual running workspace, not a duplicate Core. Connect an owner-authorized secure MCP tunnel to http://127.0.0.1:8768/mcp. This tunnel connection is a separate account setup step. Never expose the bare local MCP listener to the internet. The API key is generated locally at ~/.bean-agent/api.token, or overridden with BEAN_LOCAL_API_TOKEN. No credentials are stored in GitHub.

## Contributor identity
Install Git and gh. Set GH_CONFIG_DIR to ~/.bean-agent/github before running gh auth login, using BEAN's separately authorized contributor identity. Grant repository collaborator access only where intended. Clone the repository to a separate development workspace, commit changes on a bean/ branch, and use BEAN.exe --publish --workspace PATH --repo OWNER/REPO --login CONTRIBUTOR --title TITLE --body BODY (Linux: python -m bean.runtime.github_contributor). The publisher confirms the actual login, matching origin, clean committed branch, and opens a draft PR, never merges. No live owner login, GitHub contribution, physical Jetson or owner database is available to CI.

