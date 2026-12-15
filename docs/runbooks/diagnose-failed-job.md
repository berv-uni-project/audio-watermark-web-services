# Runbook: diagnose a failed Job

A Job ends in `failed` with a stable `error_code` and a message that is safe to show to the user.
The full exception and stack trace go to the Worker log with the Job id. Start with the code.

## 1. Get the facts

You need the Job id. Ask the user for it (the mobile app shows it), or find it from the user's id in
the `jobs` table. `GET /jobs/{id}` returns the record to its owner: `status`, `error_code`,
`error_message`, `required_bits`, `capacity_bits`, `profile`, `algorithm_id`, `audio_format`,
`input_sha256`, and the timestamps. The `result` field of a finished extract Job holds the extraction
status, `ber_estimate`, and `corrected_symbols`.

Then read the logs. Both services write one JSON object per line with `timestamp`, `level`,
`service`, `request_id`, and `job_id`. In CloudWatch Logs Insights, on the log groups
`/ecs/awws-<env>-api` and `/ecs/awws-<env>-worker`:

```
fields @timestamp, level, service, message, error_code
| filter job_id = "<job-id>"
| sort @timestamp asc
```

Watermark keys, tokens, and passwords are redacted from the logs, so you will not see them, and you
must not ask the user to send a key.

## 2. Match the error code

| `error_code` | Meaning | What to do |
|---|---|---|
| `insufficient_capacity` | The audio is too short for the Payload at this profile. The message states the minimum duration. | Not a fault. The user picks longer audio, a smaller image, a lighter profile, or Reference_Mode. See [capacity](../capacity.md). If the API said it fit and the Worker disagrees, compare `capacity_bits` on the Job with the decoded duration: a lossy or trimmed upload changes the length. |
| `timeout` | The Job stayed in `started` longer than `JOB_TIMEOUT_SECONDS` (900 seconds by default). The reaper set the code. | Look for a Worker that died or stalled: `worker-restart-loop` alarm, out-of-memory stops in ECS (`stoppedReason`), a very long audio file. Raise Worker memory or the timeout only with evidence. |
| `key_unavailable` | The Redis entry that carries the Watermark_Key expired, or could not be decrypted. | The Job waited longer than `KEY_ENTRY_TTL_SECONDS` (one hour by default), or `SECRET_KEY` changed or differs between API and Worker. Check the queue length and the [secret rotation](rotate-secrets.md) history. The user submits again. |
| `service_unavailable` | A transient infrastructure error (database, Redis, S3) persisted through 3 retries. | Check readiness, the `db-cpu`, `db-free-storage`, and `redis-memory` alarms, and the S3 status. Look at the `transient failure:` warnings in the Worker log. |
| `input_not_found` | An uploaded object is missing. | The S3 lifecycle rule deleted it (retention is 30 days) or it was never uploaded. The user uploads again. |
| `input_too_large` | An object is above the size limit. | The limit is `MAX_AUDIO_BYTES` or the image limit. A file that grew after upload checks is unusual. Check the upload path. |
| `unsupported_format` | The container or sample format has no handler, or is not a supported PCM layout. | See [formats](../formats.md). WAV is the only built-in handler. |
| `invalid_payload`, `invalid_strength` | The request values do not fit the algorithm. | Normally the API rejects these earlier with HTTP 422. A Job that reaches the Worker with them is a validation gap. Open an issue. |
| `decode_failed`, `header_decode_failed`, `body_decode_failed` | Extraction could not recover a Payload. | Usually the audio carries no watermark, a wrong key, or too much damage. An extract that finds nothing normally finishes with the status `not_found`, not `failed`. Compare the profile with the one used to embed: the spreading factor and the ECC rate are not stored in the audio. |
| `unknown_profile`, `unknown_algorithm`, `algorithm_not_available` | The profile or algorithm name is not defined. | `qim-v1` is reserved and not implemented. Check profile names in the settings (`PROFILE_<NAME>_*`). |
| `internal_error` | An unexpected exception. | Read the stack trace in the Worker log for the Job id. This is a bug. Open an issue with the log lines (no keys), the audio format, size, and duration. |

Codes come from `backend/watermark_core/errors.py` and `backend/worker/processing.py`. A code that
is not in this table was added after this page: read it there.

## 3. Check the Job is not stuck

- `queued` for a long time: the Worker is not taking work. Check `worker` `running` count, the
  `QueueLength` metric, and the [scaling runbook](scale-worker.md).
- `started` for longer than the timeout: the reaper marks it `failed` with `timeout` within about a
  minute (`REAPER_INTERVAL_SECONDS`). If it does not, the Worker's periodic task is not running.
  Look for the log line `job timed out`.
- `failed` and the user says nothing was wrong: see `error_code` above, then confirm that the result key was not written
  (a failed Job has no `download_url`).

## 4. Reproduce locally

You can reproduce an embed or extract problem with the core library alone, without any service:

```bash
cd backend
python -m pytest tests/test_ss_v1_extractor.py -m "not slow"
```

For a user file, decode it with the format registry and run the Embedder or Extractor on the
`AudioBuffer`, as the examples in the [developer guide](../developer-guide.md) do. Use a test key, and
never put a customer's Watermark_Key in a script or an issue.

## 5. Close the loop

- A user error: tell the user what to change.
- A platform error: open an issue with the Job id, the `error_code`, the time, and the relevant log
  lines. Mention the commit SHA of the running image (the `image_tag`).
- A repeated pattern: check whether the `job-failure-rate` alarm threshold (20 percent of at least 5 Jobs
  in the period) fits. Failures caused by bad user input count towards that alarm too.
