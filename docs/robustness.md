# Measured robustness and Net_Bit_Rate

Results of the Robustness_Suite (`backend/watermark_core/robustness.py`) and what they mean. The
algorithm is in [algorithm](algorithm.md), capacity in [capacity](capacity.md), and the attacker model
in the [threat model](threat-model.md).

> **Status: the default settings do not pass the gate.** In the measurements below, `ss-v1` with the
> built-in profile strengths recovered **0 percent** of Payloads, even with no attack. With the
> strength raised to 0.3, the default profile recovers after MP3, scaling, and noise, but not after
> resampling. The profile defaults need tuning before the 95 percent gate of Requirement 8.14 can
> pass. Until then, the numbers here describe the current code, not a target that is met.

## How the suite measures

- **Corpus.** Deterministic synthetic audio: mono, 44.1 kHz, slow notes with six harmonics plus
  low-level filtered noise. The full corpus is 6 clips of 20 seconds. The CI smoke subset is 2 clips
  of 8 seconds. Synthetic audio is not music or speech. Results on real recordings can differ.
- **Payload.** A random 64-bit Reference_ID per clip, with a fixed key per clip.
- **Recovery.** A trial counts as recovered only when the extraction status is `verified` and the
  Payload equals the one embedded.
- **Attacks.** The default Attack_Profile (MP3 128 kbps, resampling to 22.05 kHz and back, scaling by
  0.5, white noise at 30 dB SNR) is gated at 95 percent for the default profile `standard`. The
  stronger attacks (AAC 128 kbps, scaling by 2.0, cutting 10 percent from the start, deleting 1 second
  from the middle, low-pass at 8 kHz, 8-bit requantisation) and the other profiles are recorded with no
  threshold. A `none` control shows recovery with no attack. MP3 and AAC need `ffmpeg`.
- **Net_Bit_Rate.** Payload bits per second of audio for **one copy**: the Payload bits times the
  channel rate (coded bits per second that the layout offers), divided by the length of one copy
  (preamble, coded header, coded body, and tag). It depends on the layout and the Payload size, not on
  the attacks.

Run it yourself:

```bash
cd backend
python -m watermark_core.robustness --smoke --json robustness-smoke.json   # gated subset (CI)
python -m watermark_core.robustness --json robustness.json                 # full corpus, slow
python -m watermark_core.robustness --smoke --strength 0.3                 # try another strength
```

## Measured Net_Bit_Rate

Measured with the code on this branch, 44.1 kHz corpus. The channel rate is the same for 8-second and
20-second clips.

| Profile | Configured `net_bit_rate` | Measured channel rate (coded bit/s) | Measured Net_Bit_Rate, 64-bit Reference_ID | Measured Net_Bit_Rate, 256-byte text |
|---|---|---|---|---|
| `light` | 200 | 343.3 | 43.6 bit/s | 223.6 bit/s |
| `standard` | 100 | 171.7 | 18.8 bit/s | 77.2 bit/s |
| `robust` | 50 | 85.8 | 7.6 bit/s | 26.1 bit/s |

How to read this:

- The configured `net_bit_rate` is compared by the Capacity_Estimator with *coded* bits (header, body,
  tag, and ECC). The measured channel rate is the same kind of number, and it is above the configured
  value for every profile, so at 44.1 kHz the configured value is the binding limit and is
  conservative by a factor of about 1.7.
- The Net_Bit_Rate in Payload bits is much lower, and it grows with the Payload: a short Payload pays
  the fixed overhead (32-bit preamble, 296-bit coded header, 64-bit tag) on few bits.
- These rates say how many bits fit. They say nothing about whether the bits survive. At the current
  default strengths, none survived (next section).

Requirement 16.2 asks to replace the configured `net_bit_rate` with the measured value. That has not
been done. The configured values are kept because the measurement shows that recovery, not the slot
count, is the limit today. Revisit the values after the strengths are tuned.

## Measured recovery

Single runs on this branch with `ffmpeg` available. `n/n` is recovered trials over trials.

### Default strengths (built-in profiles)

| Run | Profile (strength) | `none` | `mp3_128k` | `resample_22k` | `scale_0.5` | `awgn_30db` |
|---|---|---|---|---|---|---|
| Smoke: 2 clips x 8 s | `standard` (0.02) | not run | 0/2 | 0/2 | 0/2 | 0/2 |
| Control: 2 clips x 20 s | `light` (0.01) | 0/2 | not run | not run | not run | not run |
| Control: 2 clips x 20 s | `standard` (0.02) | 0/2 | not run | not run | not run | not run |
| Control: 2 clips x 20 s | `robust` (0.04) | 0/2 | not run | not run | not run | not run |

The gate fails: 0 percent for every attack of the default Attack_Profile. The control shows the
cause is not an attack. At the default strengths the watermark is too weak against this host signal
for the preamble search or the ECC to succeed. The CI step `Robustness_Suite smoke` in
`.github/workflows/backend.yml` runs the same smoke command, so it fails with these defaults.

### Strength raised to 0.3 (`--strength 0.3`)

| Run | Profile (strength) | `none` | `mp3_128k` | `resample_22k` | `scale_0.5` | `awgn_30db` |
|---|---|---|---|---|---|---|
| Smoke: 2 clips x 8 s | `standard` (0.3, still clamped to at least 30 dB SNR) | 2/2 | 2/2 | 0/2 | 2/2 | 2/2 |

With a stronger watermark the scheme survives MP3 at 128 kbps, scaling, and noise at 30 dB on this
corpus, but resampling to 22.05 kHz and back still breaks it. A likely reason, not yet confirmed by a
measurement: the band reaches 12 kHz, while resampling to 22.05 kHz removes everything above about
11 kHz, so part of every slot is lost. Two trials per attack is far too few to claim a rate: this run
shows direction, not a recovery rate.

### Stronger attacks and the full corpus

**Not measured.** The full corpus run (6 clips x 20 s, all profiles, all attacks) was started and
stopped, because the control run already showed 0 percent at the default strengths, so every attack
would also be 0 percent. Requirement 8.7 asks to publish the recovery rates for truncation, segment
deletion, low-pass, and requantisation. Those numbers do not exist yet. Measure them after the
strengths are tuned, and fill in this table:

| Attack | `light` | `standard` | `robust` |
|---|---|---|---|
| `aac_128k` | not measured | not measured | not measured |
| `scale_2.0` | not measured | not measured | not measured |
| `truncate_10pct` | not measured | not measured | not measured |
| `delete_1s` | not measured | not measured | not measured |
| `lowpass_8k` | not measured | not measured | not measured |
| `requantise_8bit` | not measured | not measured | not measured |

## What to do next

These are recommendations from the measurements, not changes that were made:

1. Find the lowest `strength` per profile at which the `none` control and the default Attack_Profile
   recover on the full corpus, using `--strength`. Check the audibility of that strength (the default
   profile stays clamped to at least 30 dB SNR, the others are not clamped).
2. Look at resampling separately: the band edge (12 kHz) against the 11.025 kHz Nyquist limit of the
   attack.
3. Set the new strengths through `PROFILE_<NAME>_STRENGTH` or the built-in defaults, run the full
   suite, record the numbers in this file with the date and the commit, and then decide on the
   `net_bit_rate` replacement of Requirement 16.2.

The unit tests in `backend/tests/test_robustness_suite.py` pass. They test the suite with a strength
of 0.3, so they do not catch the failure of the default strengths.

## Measurement record

| Date | Commit | Command | Environment | Result |
|---|---|---|---|---|
| 2026-12-15 | `9c314e9` plus uncommitted docs | `--smoke` | Windows, Python 3.15.2, `ffmpeg` on PATH | gate failed, 0/2 for every gated attack |
| 2026-12-15 | same | `--clips 2 --seconds 20 --attacks none` | same | 0/2 for every profile |
| 2026-12-15 | same | `--smoke --strength 0.3 --attacks none mp3_128k resample_22k scale_0.5 awgn_30db` | same | see the table above |
| 2026-12-15 | same | full run | same | stopped before it finished, no result |

The Net_Bit_Rate values come from `channel_bit_rate` and `measure_net_bit_rate` of the same module, run
on corpus clips of 8 and 20 seconds.
