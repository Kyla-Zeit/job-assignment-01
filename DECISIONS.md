# Engineering decisions

## Invariants identified

- A logical telemetry event is identified by `(deviceId, bootId, sequence)`.
  Re-delivery of that tuple is idempotent, while reuse of a sequence after a
  registered reboot is a distinct event.
- Boot IDs are opaque. Current-state ordering uses the server-assigned boot
  generation first and the event sequence second.
- `deviceTime` is diagnostic metadata; it never decides which event is current.
- Every accepted nonduplicate event remains in raw audit history, including a
  stale event that does not change current state.
- A realtime notification represents a committed current-state change. Failed
  transactions, duplicates, and stale events do not produce notifications.
- WebSocket delivery is best-effort. The database snapshot is authoritative,
  every client has bounded pending work, and one client cannot stall another.

## Incidents fixed

- The raw event uniqueness constraint omitted `boot_id`, so sequence reuse after
  a device restart was incorrectly classified as a duplicate and lost from
  history.
- Current state was ordered by `device_time`. A future-skewed clock could block
  later readings, and a delayed reading with a newer timestamp could move state
  backward.
- The service published a speculative state before the database transaction.
  A failed transaction, duplicate, or stale event could therefore reach the
  dashboard as a false successful update.
- Realtime publication awaited each socket serially. A slow socket delayed
  healthy clients and request completion, with no explicit memory bound.
- The dashboard fetched current state only at startup, so it did not recover
  changes missed during a disconnect. Its original parallel startup also let a
  slow snapshot overwrite a newer WebSocket update.

## Design choices and trade-offs

- Migration 2 rebuilds `telemetry_events` with
  `UNIQUE(device_id, boot_id, sequence)`, preserves the existing row IDs and
  payloads, recreates the receive-time index, and recalculates `current_state`
  from audit history. Rebuilding is more work during this small local migration,
  but it repairs databases whose state was already corrupted by clock ordering.
- The current-state upsert compares `(generation, sequence)` inside the same
  transaction that inserts the raw event. This keeps the ordering decision
  atomic and avoids a read/modify/write race.
- The repository returns the committed `IngestResult`; the service publishes
  only its changed state afterward. Publication is deliberately not part of the
  database transaction because WebSockets are a notification channel rather
  than durable state.
- Each WebSocket owns one sender task and a bounded queue of 32 messages.
  `publish` performs nonblocking enqueue operations. A full queue removes and
  closes that slow client with code 1013. This may drop notifications for a
  lagging dashboard, which is acceptable because reconnect resynchronizes from
  the authoritative snapshot.
- On every socket open, including reconnection, the dashboard fetches a fresh
  snapshot. Messages arriving during that request are coalesced by
  `(deviceId, metric)` and replayed using `(generation, sequence)` comparison,
  preventing a late snapshot from overwriting a newer notification.

## Schema or API compatibility concerns

- HTTP payloads/status behaviour and the WebSocket message shape are unchanged.
  Slow clients now intentionally receive WebSocket close code 1013.
- Schema migration 2 is forward-only and runs in a transaction. It preserves
  raw telemetry history while changing its unique key and repairing current
  state. Existing databases at schema version 1 upgrade automatically; a second
  open is idempotent through `schema_migrations`.
- The queue size is currently a constructor setting with a conservative default
  of 32. No new service, paid dependency, or remote runtime component was added.
- Uvicorn's `standard` extra is installed so the production entry point includes
  a local WebSocket protocol implementation; the original base install served
  HTTP correctly but could not upgrade `/ws` connections.

## Remaining risks or incomplete work

- Realtime delivery is intentionally not durable. A process crash after commit
  can lose a notification, but the dashboard recovers through its next snapshot.
- The service uses one SQLite connection protected by a process-local lock. That
  is appropriate for the required single-machine process, but it is not a
  multi-process scaling design.
- The browser reconnect behavior is covered by a dependency-free Node harness;
  it is not an end-to-end test in every supported browser engine.
- Slow-client eviction is based on queued message count rather than byte size.
  Message payloads are tightly validated and bounded, so the count still gives
  a practical memory bound for this protocol.
