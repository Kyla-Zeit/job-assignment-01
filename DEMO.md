# Solution demo

![Telemetry dashboard showing a live WebSocket connection and current device state](docs/assets/telemetry-dashboard.jpg)

The screenshot was captured from the local application at
`http://127.0.0.1:3000` while telemetry was being ingested. The green
**Realtime connected** status confirms that the production entry point
successfully upgraded the dashboard connection to WebSocket, and the device
cards show the authoritative generation and sequence values used for ordering.

## Reproduce locally

```powershell
python -m telemetry_gateway
```

In a second terminal:

```powershell
python simulator.py --devices 4 --chaos
```

Then open `http://127.0.0.1:3000`.

## Agentic development evidence

- [`AI_USAGE.md`](AI_USAGE.md) records the tool, prompt summaries, corrections,
  and verification performed during development.
- [PR #1](https://github.com/Kyla-Zeit/job-assignment-01/pull/1) reviews event
  identity, ordering, migration safety, and the transaction/publication boundary.
- [PR #2](https://github.com/Kyla-Zeit/job-assignment-01/pull/2) reviews bounded
  realtime delivery and reconnect snapshot recovery.
- [PR #3](https://github.com/Kyla-Zeit/job-assignment-01/pull/3) reviews the final
  engineering and AI-use disclosure.
