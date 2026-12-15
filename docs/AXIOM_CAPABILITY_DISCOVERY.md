# Axiom capability discovery in BEAN

The producer contract is defined by [EZ-CAD PR #73](https://github.com/danieloculus0-bot/EZ-CAD/pull/73). Use the installed application's own discovery CLI to generate a manifest. Keep the resulting JSON in a directory controlled by the host operator. Examples, after the corresponding app changes are installed:

- `python -m ezcad.agent --capabilities`
- `python -m ezcam.capabilities`
- `python -m ezfea.capabilities`
- `python -m ezstimate.capabilities --capabilities`
- `python -m capabilities --capabilities` from the ForgeQC source directory.

Redirect each command's stdout into a distinct JSON file. Do not copy manifests from untrusted sources into this directory.

Use `python -m bean.runtime.axiom_capabilities /path/to/manifests` to inspect the declared inventory locally. Set `BEAN_AXIOM_MANIFEST_DIR` in the host environment before constructing the NativeOrchestrator to make `axiom_capability_inventory` available to the existing planner. No planner argument can select a different directory.

Discovery validates the contract, operation IDs, effects and receipt fields, and reports each source file SHA-256. It does not authenticate the source, install tools, grant permissions, call external transports, or independently verify an operation. Declared qualified status is a producer assertion, not new BEAN evidence. Execution remains through explicit existing effectors (including the separate CAD bridge PR #576 if qualified and installed).

No learning, memory, updater, or execution-policy changes. Synthetic tests verify validation and registration; installed cross-process integration and deployment require separate evidence.
