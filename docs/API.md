# HTTP API

Default base URL: `http://127.0.0.1:8080`.
If `LANTERN_TOKEN` is configured, API requests require `Authorization: Bearer <token>`. Assets and `/health` remain public; job data does not. JSON bodies must be objects, at most 64 KiB, with `Content-Type: application/json`. No permissive CORS headers are sent.

| Method and path | Behavior |
| --- | --- |
| `GET /health` | Process health; not a storage durability or worker-health guarantee |
| `GET /api/overview` | Status counts, ready/scheduled split, last-minute completions, and latest 20 worker records |
| `GET /api/jobs?status=dead&limit=10&offset=0` | Paginated jobs; status optional, limit 1–100 |
| `GET /api/jobs/{id}` | Job payload, result, lease deadline, error, and event history; excludes lease token |
| `GET /api/handlers` | Supported demo-handler catalog |
| `POST /api/jobs` | Submit bounded built-in work |
| `POST /api/jobs/{id}/replay` | Reset a dead job's attempts and enqueue it immediately; body `{}` |

## Submit work

```sh
curl http://127.0.0.1:8080/api/jobs \
  -H 'Content-Type: application/json' \
  -d '{"kind":"sum","payload":{"values":[3,5,8]},"priority":0,"max_attempts":3,"delay":0,"dedupe_key":"demo:sum:1"}'
```

Response: `201` with `{"id":"..."}`. A previously used dedupe key returns its original job ID, even if that job is already complete; it does not replace the original payload. Use a new key for different logical work.

Optional fields: `priority` integer −100…100, `max_attempts` integer 1…20, `delay` 0…86400 seconds, `dedupe_key` 1…200 characters.

## Handler payloads

- `sum`: `{"values":[1,2,3]}` — up to 10,000 finite numbers, magnitude at most 1e100.
- `digest`: `{"text":"hello"}` — up to 16,000 characters; returns SHA-256 and UTF-8 byte count.
- `wait`: `{"seconds":8}` — 0…60 seconds; useful for observing running state and heartbeats.
- `flaky`: `{"failures":2}` — fail the first N attempts (0…20); needs an attempt budget greater than N to recover.

Errors use `{"error":"description"}` with `400` for invalid input or an invalid replay state, `401` for missing/invalid tokens, `403` for rejected origin/host, `404` for missing jobs/routes, and `503` for SQLite contention. API responses are not cached.
