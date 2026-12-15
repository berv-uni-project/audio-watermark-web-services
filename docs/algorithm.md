# Watermark algorithm, header format, and ECC parameters

This page describes what the code in `backend/watermark_core/` does. When the code and this page
disagree, the code is right, and this page has a bug. Why the algorithm was chosen is in
[ADR-0004](adr/0004-keyed-spread-spectrum.md). What it survives is in [robustness](robustness.md) and
the [threat model](threat-model.md). How much it can carry is in [capacity](capacity.md).

## Algorithms in the registry

| Id | Status | Blind extraction | Key use | Source |
|---|---|---|---|---|
| `ss-v1` | Default. Used when a request names no algorithm. | Yes. Needs only the audio and the key. | HKDF-derived seed, chips, preamble, and MAC key | `ss_v1.py`, `ss_v1_extractor.py`, `ss_v1_layout.py` |
| `dwt-legacy-v1` | Selectable by name, never the default. | No. Needs the original audio and the image size. | HKDF-derived Arnold rounds only | `dwt_legacy.py` |
| `qim-v1` | Reserved id, not implemented. Asking for it raises `algorithm_not_available`. | Not applicable | Not applicable | `registry.py` |

`dwt-legacy-v1` is a port of the original additive scheme: pixels of a scrambled square picture are
added to the level-2 Haar detail coefficients. It has no spreading, no synchronisation, and
the key gives almost no secrecy. It exists for continuity, not for protection. The `qim-v1` variant
is built only if the benchmark shows that it beats `ss-v1` in measured Net_Bit_Rate or recovery rate
(Requirement 6.20). The benchmark has not been run against a QIM candidate, because none exists.

The Embedder is chosen by algorithm id. The Extractor is chosen by the **algorithm version in the
header** for `ss-v1`, so a newer algorithm version stays extractable by its own code path. The
legacy algorithm has no header, so its Extractor is chosen by id.

## `ss-v1` embedding

The Embedder is a pure function of the audio, the bits, the keys, and the Robustness_Profile.

1. **Frames.** Each channel is cut into non-overlapping frames of `frame_len` samples. The frame
   length scales with the sample rate: 2048 samples at 44.1 kHz, rounded to a power of two between
   256 and 8192 (512 at 8 kHz, 1024 at 16 and 22.05 kHz, 2048 at 44.1 and 48 kHz). A tail shorter than a
   frame is left unchanged.
2. **Band.** A real FFT with orthonormal scaling moves each frame to the frequency domain. The band is
   1 kHz up to 12 kHz, capped at 0.45 of the sample rate. The real and imaginary parts of its bins,
   frame after frame, form one *coefficient stream*.
3. **Slots.** The stream is cut into slots of `spreading_factor` coefficients. One slot carries one bit.
4. **Chips.** Slot `j` of a copy is spread with a keyed sequence of +1 and -1 values, derived from the
   key and `j` alone, so the Extractor can rebuild any prefix without knowing the total length.
5. **Copy.** One copy is a 32-bit keyed **preamble** followed by the encoded bits. Whole copies repeat
   along the timeline while slots remain.
6. **Write.** A bit `b` adds `amplitude * (2b - 1) * chips` to its slot. The amplitude is `strength`
   times the RMS of the channel's band coefficients, so the watermark follows the loudness of the host.
7. **SNR clamp.** In the default profile (`standard`) the amplitude is reduced when needed so that the
   signal-to-noise ratio between the original and the watermarked audio is at least 30 dB
   (`MIN_SNR_DB`, with a margin of 0.05 dB). Other profiles are not clamped: their `strength` decides
   the audibility. The SNR of `light` and `robust` is not measured on this page.
8. **Channels.** Every channel carries the same bits with the same chips, so a mono mix recovers them.
9. **Clip.** The result is clipped to [-1, 1] and keeps the sample rate, channel count, and bit depth.

Capacity check: if the encoded bits exceed the physical slot count minus the preamble, or the
profile's `net_bit_rate` times the duration, the Embedder raises `InsufficientCapacity` with the
capacity in bits and the minimum duration in seconds ([capacity](capacity.md)).

Output is deterministic: the same audio, Payload, key, and profile give identical samples. The
pseudo-random streams are NumPy `PCG64`, seeded from HKDF output, so they do not depend on the
platform.

## `ss-v1` extraction

1. **Mono mix.** The channels are averaged.
2. **Synchronisation.** For every frame offset, the coefficient stream is correlated with the keyed
   preamble template. The correlation is a z-score, with each frame weighted by the inverse of its
   variance, so loud passages count less. A hit needs a z-score of at least 4.5. The strongest three
   hits are tried in order. This is what finds the watermark after cropping or shifting (Requirement
   8.8). A wrong key gives a different template, so nothing is found.
3. **Search span.** The blind search looks at the first 12 seconds of the audio (`SYNC_SPAN_S`). A
   copy must start within that span. Copies repeat along the timeline, so cutting the start works as
   long as a whole copy still begins in the first 12 seconds of what remains. A copy longer than about
   12 seconds (see [capacity](capacity.md)) cannot be re-found after its first part is cut off.
4. **Copy length.** The header of one copy, or of several copies suggested by a period search, is
   decoded. Its length field gives the exact copy length.
5. **Soft combination.** The correlation of every slot with its keyed chips is summed over all
   complete copies, then hard decisions go to the codec (Requirement 8.9).
6. **Status.** `verified` when the keyed Integrity_Tag matches. `unverified` when ECC and header
   succeed but the tag does not. `not_found` otherwise. A result also reports the estimated BER before
   ECC and the number of corrected symbols (Requirement 8.4).
7. **With the original.** When the original audio is supplied, it is aligned by cross-correlation and
   removed (after a gain fit), and the residual is extracted. If that does not succeed, the blind path
   still runs (Requirement 6.12).

The Extractor needs the **spreading factor and ECC rate of the profile that embedded the Payload**.
They are profile settings and are not stored in the audio. Extract with the profile that was used to
embed. The Job record stores the profile name.

## Key derivation

The user's Watermark_Key (at least 8 characters, enforced by the API) goes through HKDF-SHA256
(RFC 5869, fixed salt `watermark-core/hkdf-salt/v1`). Three independent 32-byte sub-keys come out, each
with its own context string:

| Sub-key | Used for |
|---|---|
| `seed` | Chip sequences, via per-purpose PCG64 streams |
| `mac_key` | The Integrity_Tag (HMAC-SHA256) |
| `sync_key` | The preamble |

256 bits of output is above the 128-bit minimum of Requirement 6.3. A sum of character codes is never
used. The security of the result still depends on the key's own entropy: a short or guessable key can
be guessed (see the [threat model](threat-model.md)).

## Header and body layout

Everything is written most significant bit first. The coded stream is
`header (Reed-Solomon coded) | body + Integrity_Tag (Reed-Solomon coded)`.

### Header: 96 bits before ECC

| Field | Bits | Notes |
|---|---|---|
| Magic | 16 | `0x5753` ("WS") |
| Algorithm version | 8 | `1` for `ss-v1`. Selects the Extractor. |
| Payload type | 4 | 1 image, 2 text, 3 reference |
| Payload length | 24 | Body length in bytes, after compression, without the tag. Not zero. |
| Image width | 12 | 0 for text and reference. At most 4095. |
| Image height | 12 | 0 for text and reference. At most 4095. |
| Image mode | 4 | 1 `1bit`, 2 `palette`, 3 `gray8`. 0 for text and reference. |
| Header checksum | 16 | CRC-16/CCITT-FALSE over the first 80 bits |

### Body and tag

| Payload | Body |
|---|---|
| Text | UTF-8 bytes, 1 to 256 bytes at the API |
| Reference | The 64-bit Reference_ID, big-endian (8 bytes) |
| Image | The Payload_Compressor output (below) |

The **Integrity_Tag** is the first 64 bits of HMAC-SHA256 over `header || body`, with `mac_key`. It is
appended to the body before ECC.

### Image body (Payload_Compressor)

`mode: u8 | width: u32 | height: u32 | body`, big-endian. Lossless in all modes:

- `1bit`: pixels packed 8 per byte.
- `palette`: up to 256 colours. `n - 1` as one byte, `n` RGB triples, then zlib-compressed indices.
- `gray8`: zlib-compressed rows after a per-row "Sub" filter (each byte minus its left neighbour).

The image body carries its own mode, width, and height, and the decoder checks them against the
header. A mismatch fails as `body_decode_failed`. The compressed size depends on the image. The
Capacity_Estimator uses the uncompressed size unless the caller gives the compressed size, so it is an
upper bound (see [capacity](capacity.md)).

## ECC parameters

Reed-Solomon over GF(2^8) (the `reedsolo` library). Symbols are bytes, so rates apply to whole bytes.

- **Header.** One block with rate 0.33. The 12 header bytes become 37 coded bytes (25 parity). It
  corrects up to 12 wrong bytes in the 37.
- **Body and tag.** Rate from the profile. The total coded length is `ceil(data_bytes / rate)`. The data
  is split into as few blocks as the 255-symbol limit allows, with near-equal sizes. A block with `p`
  parity symbols corrects up to `floor(p / 2)` wrong bytes.

| Profile | Body ECC rate | Parity per data byte | Example: a 64-bit Reference_ID (8 bytes + 8 byte tag) |
|---|---|---|---|
| `light` | 0.75 | about 0.33 | 16 data bytes, 6 parity: corrects 3 of 22 bytes |
| `standard` | 0.5 | 1.0 | 16 data bytes, 16 parity: corrects 8 of 32 bytes |
| `robust` | 0.33 | about 2.0 | 16 data bytes, 33 parity: corrects 16 of 49 bytes |

Reed-Solomon decoding fails outright when a block has more errors than it can correct. The decoder
then reports `header_decode_failed` or `body_decode_failed`, and the Extractor reports `not_found`.
A decode that "succeeds" with errors beyond the limit is rejected by the CRC (header) or the
Integrity_Tag (body), as `not_found` or `unverified`.

Coded length is the same function everywhere: `capacity.coded_symbols` is used by both the codec and
the Capacity_Estimator, and a test asserts that `len(encode(...))` equals `required_bits`, so the
estimate cannot drift away from the real stream.

## Profiles

Defaults from `profiles.py`. They can be overridden by `PROFILE_<NAME>_<FIELD>` settings, and a new
name can add a profile.

| Profile | `net_bit_rate` (configured) | `strength` | `spreading_factor` | `ecc_rate` | `lossy_tolerant` |
|---|---|---|---|---|---|
| `light` | 200 | 0.01 | 64 | 0.75 | false |
| `standard` (default) | 100 | 0.02 | 128 | 0.5 | false |
| `robust` | 50 | 0.04 | 256 | 0.33 | true |

The `net_bit_rate` values are starting assumptions. [Robustness](robustness.md) lists what the
benchmark measured. The measurement also shows that the built-in `strength` values are too low: no
Payload was recovered at those strengths on the benchmark corpus, even without an attack, while a
strength of 0.3 recovered after MP3, scaling, and noise. The strengths need tuning. A user-supplied `strength` must lie between 0.001 and 0.5, otherwise the request
fails with `invalid_strength`.

`lossy_tolerant` is a profile field and is shown by the settings, but no code reads it yet: no lossy
Audio_Format_Handler exists, so nothing selects a different strength for a lossy format. See
[formats](formats.md).
