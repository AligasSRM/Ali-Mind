# Ali-Mind Write Mode Control — v1

## Status and scope

This change adds a local, fail-closed control gate in the `AligasSRM/Ali-Mind` repository. It does not connect Ali-Mind to ALI-QX yet and does not perform filesystem, Git, GitHub, or Android operations.

The controller is process-local and uses only the Python standard library. Every new controller starts in `READ_ONLY`. Restarting the process therefore disables write mode again.

## User control

- `enable_write_mode(actor, confirmed=True)` enables proposal forwarding only after an explicit confirmation.
- `disable_write_mode(actor, confirmed=True)` returns to read-only mode.
- Every transition increments a generation number. Downstream adapters must compare the generation immediately before forwarding/executing a proposal so an old proposal cannot silently survive a disable/re-enable cycle.
- Mode changes are recorded in an in-memory audit list. This is diagnostic evidence for the current process, not a durable audit log.

## Write proposal policy

While write mode is disabled, every write proposal returns `DENY`.

While enabled, only `create`, `update`, and `document` proposals can pass the local gate. They must specify a repository, a non-`main` branch, a 40-character expected branch-head SHA, and a bounded list of safe repository-relative paths.

The gate rejects:
- direct writes to `main`;
- delete, merge, publish, dependency-change, and permission-change operations;
- absolute paths, traversal, backslashes, `.git` metadata, and `.github/workflows` paths;
- missing or malformed branch-head evidence, empty/duplicate/oversized path lists.

A passing result is `REQUIRE_ANDROID_APPROVAL`, not permission to write. It means only that a proposal may be forwarded to the existing trusted Android approval flow. Android must still display the exact diff and target project, verify the current project/branch/head and path scope, require the user's approval, and use the existing Ed25519-protected QX repair path. No generic filesystem-write endpoint is introduced.

## Explicit limitations

1. This module does not authenticate the actor label or provide a user interface for the toggle.
2. The generation value is a coordination signal, not a cryptographic credential. A future adapter must bind it to a trusted session and reject stale generations.
3. The audit list is in memory only and is lost on process restart.
4. Pending Android approvals are not cancelled by this module alone. The Android/MCP adapter must check the current generation at approval and execution time.
5. The module does not connect to ALI-QX, create files there, run tests there, or change any ALI-QX repository state.
6. No package installation is required; the module uses only Python standard-library components.

## Verification

The unit tests are discovered by the repository's existing `python -m unittest discover -v` workflow. They cover default read-only behavior, explicit enable/disable, generation changes, audit events, operation and path restrictions, and restart-safe default behavior.

A passing unit-test workflow does not prove Android integration or live write execution. Those require a later, separately scoped integration change.
