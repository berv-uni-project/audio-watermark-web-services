# Threat model

What the watermark protects, who the attacker is, what the scheme resists, and what it does not
(Requirement 8.10). The algorithm is in [algorithm](algorithm.md). Measured results are in
[robustness](robustness.md). Platform-level security (authentication, storage, secrets) is covered at
the end.

## What is protected

| Asset | Goal |
|---|---|
| The watermark in a file | A rights holder can later show that a file carries their Payload (text, image, or Reference_ID). |
| Authenticity of an extracted Payload | A result reported as `verified` was written by someone who knew the Watermark_Key. |
| The Watermark_Key | Not stored at rest, never returned, never logged. |
| Users' files and Jobs | One user cannot read or use another user's data. |

A watermark is evidence, not proof of ownership by itself. It shows that someone with the key marked
this audio. It does not show who held the copyright first, and it says nothing about audio that
carries no watermark.

## Attacker model

The attacker:

- has the watermarked audio and can process it freely with common tools (re-encoding, filtering, editing, noise);
- knows the algorithm, the code, and this document (the scheme must not depend on secrecy of the design);
- does **not** know the Watermark_Key, and cannot read the Platform's database, Redis, or storage;
- may have the Platform's public API and a valid account of their own.

Out of scope: an attacker who holds the Watermark_Key, who controls the Platform's infrastructure, or
who has the original unmarked audio *and* a way to compare (see "Attacks that are not resisted").

## Security properties

| Property | How it holds | Requirement |
|---|---|---|
| A wrong key finds nothing | The preamble and chips are keyed. With the wrong key the correlation stays below the threshold and the result is `not_found`. The result never contains image noise. | 8.3 |
| Forged or damaged Payloads are not presented as authentic | ECC and header checks can pass for a corrupted body, but the keyed 64-bit HMAC tag then fails, and the result is `unverified`. | 8.1, 8.2 |
| Header tampering is detected | The header has a CRC-16 and its own stronger ECC. A bad magic or version is rejected. | 6.10 |
| The key has real entropy to work with | HKDF-SHA256 derives independent seed, MAC, and sync keys. No sum of character codes. | 6.3 |
| Keys are not leaked by the service | Not returned in any response, not stored in PostgreSQL, redacted in logs. They travel to the Worker in a short-lived encrypted Redis entry that is deleted when the Job ends. | 8.12 |
| Input and output are fingerprinted | The Job stores SHA-256 hashes of the input and output audio. | 8.11 |

## Attacks and what the scheme does

The column "Design intent" says what the design is meant to do. The column "Measured" is the
Robustness_Suite result from [robustness](robustness.md), on synthetic audio.

> **At the current default strengths nothing is recovered, even with no attack** (0 of 2 trials per
> profile). The design intents below are not met by the defaults today. The "Measured" column shows the
> only positive evidence, from a run with the strength raised to 0.3 on 2 clips, which is too few trials
> to state a rate.

| Attack | Design intent | Measured |
|---|---|---|
| MP3 re-encoding at 128 kbps | Survives in the default profile (gated at 95 percent) | Defaults: 0/2. Strength 0.3: 2/2. |
| AAC re-encoding at 128 kbps | Survives like MP3 | Not measured |
| Resampling to 22.05 kHz and back | Survives on the part of the band below the new Nyquist limit of 11.025 kHz (gated) | Defaults: 0/2. Strength 0.3: 0/2, so it fails even with a strong watermark. |
| Amplitude scaling by 0.5 | Survives. The correlation does not depend on scale (gated). | Defaults: 0/2. Strength 0.3: 2/2. |
| Amplitude scaling by 2.0 | Survives where the audio does not clip | Not measured |
| Additive white noise at 30 dB SNR | Survives in the default profile (gated) | Defaults: 0/2. Strength 0.3: 2/2. |
| Cropping the start | The preamble search finds the start offset again, within the search span (see [algorithm](algorithm.md)) | Not measured by the suite. Unit tests cover the search. |
| Deleting a segment | Copies repeat along the timeline. A remaining whole copy is decoded, and copies are combined. | Not measured by the suite. Unit tests cover the combination. |
| Low-pass filter at 8 kHz | The upper part of the band is lost, and the lower coefficients still carry the bits | Not measured |
| Requantisation to 8 bits | Adds noise at a level close to the watermark | Not measured |
| Brute-force guess of the key | Each guess is a full extraction run (correlation over every frame offset), which is slow. Nothing limits an offline attacker who has the audio. A short or common key falls. | Not measured. Use a long random key. The API enforces only a minimum of 8 characters. |

Results for the stronger attacks have no pass threshold until the first measurement sets one
(Requirement 8.7). Treat any measurement as information, not as a guarantee.

## Attacks that are not resisted

These are known limits. Do not rely on the watermark against them.

1. **Collusion and original-comparison attacks.** An attacker with the original unmarked audio, or
   with several differently marked copies, can estimate and subtract the watermark. The legacy
   `dwt-legacy-v1` algorithm is non-blind and needs the original by design.
2. **Strong time-scale changes.** Speed or pitch change, time stretching, and sample dropping by
   resampling to a different rate without correcting it shift the frame grid and the slot grid by more
   than the synchronisation search expects. The search handles offsets in samples, not stretching. No
   measurement exists for these.
3. **Re-recording through a speaker and a microphone** (the analogue hole), heavy dynamic-range
   compression, and codec chains at low bit rates. No measurement exists. Expect a lower recovery
   rate than in the tables.
4. **Removal by a key holder.** Anyone with the Watermark_Key can extract the structure and can build a
   forged watermark that verifies. The tag proves knowledge of the key, not who the person is.
5. **Overwriting.** An attacker can embed their own watermark on top of yours. Both may be
   recoverable, with different keys, and the audio will carry more added noise. The scheme does not order
   them in time.
6. **Large-scale damage.** Cutting so much that no complete copy remains, or noise below about 30 dB SNR,
   leaves too few correct bits for the ECC. The result is `not_found`.
7. **Disclosing the presence of a watermark.** An attacker who does not know the key cannot read the
   Payload. Statistical tests might still reveal that the band was modified. The scheme does not hide
   its existence.
8. **A weak key.** The security of everything above rests on the Watermark_Key. 8 characters is the
   enforced minimum, not a recommendation.
9. **The legacy algorithm.** `dwt-legacy-v1` has no spreading and no synchronisation, and its key only
   selects a number of scrambling rounds. It gives no protection against a determined attacker.

## What `verified` means

`verified` means: the header and ECC decoded, and the HMAC tag matches under the supplied Watermark_Key.
Anyone without the key has a 2^-64 chance of producing a matching tag for a given body. It does not mean
the audio is unaltered. A `verified` result after an attack tells you the Payload survived. An
`unverified` result means the bits decoded but the tag failed (a damaged body that ECC repaired to a
different value, a different key, or a forged Payload). `not_found` covers a wrong key, no watermark,
and too much damage, and the three cannot be told apart from the result.

## Platform threats

| Threat | Control |
|---|---|
| Unauthenticated access | Every endpoint except liveness, readiness, and the OpenAPI schema needs a valid Auth0 JWT. Signature, issuer, audience, and expiry are checked against the published keys. |
| Access to another user's Jobs or files | Jobs are filtered by the token's subject. A Job of another user returns 404. Storage keys must lie under the caller's prefix, otherwise 403. |
| Token theft from the queue | The API passes only `job_id` and `owner_id` to Celery, never a token. |
| Oversized or hostile input | Size caps (audio, image, reference image), image dimension caps, a decompression bound in the image decoder, strict validation of payload and key lengths. |
| Abuse and flooding | Rate limits per user and per client address, HTTP 429 above the limit. |
| Secret leakage | Secrets in Secrets Manager, injected at start. Logs redact tokens, keys, and passwords. See the [rotation runbook](runbooks/rotate-secrets.md). |
| Reference images leaking | The download link for a stored image is issued only when the extraction is `verified`, and only to the owner. |
| Compromised Redis | The Watermark_Key entry is encrypted with a key derived from `SECRET_KEY` and expires in an hour by default. An attacker with Redis access and `SECRET_KEY` could read keys of Jobs that are in flight. |
| Local emulator | The local S3 emulator runs without authentication on the loopback address only, with static test keys. It is for development and must not be reachable from other machines. |

Security scanning of the code and dependencies is described in [security-scanning](security-scanning.md).
