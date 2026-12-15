# ADR-0004: Keyed spread-spectrum as the default watermark algorithm (Decision D)

Status: Accepted

## Context

The legacy additive DWT scheme is non-blind, uses a weak key, has no error correction, and breaks
under compression. The platform needs blind extraction, a real key, and recovery after common
edits.

## Decision

The default algorithm is `ss-v1`: a keyed spread-spectrum embedder in a DWT or STFT band, with
Reed-Solomon error correction, a keyed synchronisation pattern, and a keyed HMAC Integrity_Tag.
Keys come from HKDF-SHA256. The legacy DWT scheme stays selectable as `dwt-legacy-v1` and is not
the default. A QIM variant is built only if the Robustness_Suite benchmarks justify it
(Requirement 6.20). Algorithms sit behind the Algorithm_Registry, and the extractor is chosen by
the version in the watermark header.

## Alternatives considered

| Option | Why not the default |
|---|---|
| Keep additive DWT | Non-blind, weak key, no ECC, fragile to compression |
| DWT-DCT with QIM and ECC | Good candidate; needs tuning. Optional until measured |
| Echo hiding | Audible at higher capacity, weaker against filtering |
| Neural watermarking | Needs a model and heavy compute, hard to audit |

## Consequences

- Capacity is low. The assumed 50 to 200 bits per second is a hypothesis. The measured Net_Bit_Rate
  of each Robustness_Profile replaces it (Requirement 16.2).
- The extractor has to search for the synchronisation pattern across offsets.
- A wrong key yields `not_found`. Matching ECC and header with a failing tag yields `unverified`.
  A matching tag yields `verified`.
- Embedding is deterministic: equal inputs give byte-identical output.

Related requirements: 6, 7, 8, 16.

As built: [algorithm](../algorithm.md) (the band is an FFT band of fixed-size frames),
[measured robustness and Net_Bit_Rate](../robustness.md), [threat model](../threat-model.md).
