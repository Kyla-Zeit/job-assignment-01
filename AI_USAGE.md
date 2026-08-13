# AI usage record

## Tools used

- I directed OpenAI Codex desktop through repository analysis, implementation,
  test creation, local checks, and preparation of the Git/PR workflow.
- The Codex session used separate review passes to challenge the
  persistence/ordering and realtime/reconnect designs and feature diffs.

## Important prompts or prompt summaries

- Initial broad prompt: work through the complete take-home assignment while
  following the normative protocol and runtime contracts, preserving
  compatibility and local-only operation.
- Analyze event identity, boot generations, out-of-order delivery, clock skew,
  and the database/publication boundary; propose minimal fixes and focused
  failure-mode tests.
- Analyze WebSocket slow-client isolation, bounded memory, and reconnect
  snapshot recovery, including the snapshot-versus-notification race.
- Review each feature diff strictly for migration safety, concurrency errors,
  hidden-test risks, and test quality before it was merged.

## Generated output rejected or corrected

- An initial migration plan repaired the raw-event unique key but did not repair
  `current_state` rows already selected by the old device-time rule. The review
  cycle corrected this by rebuilding current state from preserved audit rows and
  adding a poisoned version-1 database regression test.
- An early service fake recorded a successful commit before its configured
  failure path. Review caught that the test overstated what it proved; the
  marker now occurs only on successful repository return.
- A naive reconnect suggestion to fetch a snapshot on socket open was rejected
  because a notification arriving during the fetch could be overwritten. The
  implementation buffers and orders in-flight updates before rendering.
- A first slow-client cleanup path cancelled its sender without awaiting task
  completion. It was tightened to retire the task before closing the socket.
- A live browser check revealed that plain Uvicorn lacked an installed WebSocket
  transport even though in-process API tests passed. The final patch changed the
  runtime dependency to `uvicorn[standard]` and added a dependency regression
  test.

## Automated verification run in the Codex session

- Ran the complete Python suite: `python -m pytest` (`25 passed`).
- Ran bytecode compilation over the application, simulator, and tests:
  `python -m compileall -q telemetry_gateway simulator.py tests`.
- Ran the dependency-free dashboard reconnect harness directly with Node.js:
  `node tests/dashboard_reconnect.mjs`.
- Ran `git diff --check` for whitespace errors.
- Added focused tests for boot registration and identity, duplicate and stale
  delivery, generation/sequence ordering, clock skew, version-1 migration and
  state repair, commit-before-publish, publication suppression on failure,
  bounded slow-client eviction, client send failure, serialized per-client
  writes, API WebSocket cleanup, and reconnect snapshot race handling.
- Separate AI review passes raised the issues described above; their feedback
  was advisory, the fixes were applied, and the final checks were rerun.
