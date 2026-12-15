# Capacity, image size, and Reference_Mode

How much watermark fits in an audio file, how to check it before uploading, and when to store the
image on the Platform instead of in the audio. The algorithm is in [algorithm](algorithm.md). The
measured recovery rates are in [robustness](robustness.md).

## The capacity assumption

Robust, error-corrected embedding carries few bits. The requirements assume **roughly 50 to 200
Payload bits per second of audio**. This is an assumption, and the configured rates below follow it:

| Profile | Configured Net_Bit_Rate | Meaning |
|---|---|---|
| `light` | 200 bit/s | Highest capacity, weakest protection |
| `standard` (default) | 100 bit/s | Balanced |
| `robust` | 50 bit/s | Lowest capacity, strongest protection |

The Net_Bit_Rate is a setting (`PROFILE_<NAME>_NET_BIT_RATE`). The Capacity_Estimator uses the
configured value. The Robustness_Suite benchmark measures the rate that the layout delivers, and
[robustness](robustness.md) lists it next to the configured value. Requirement 16.2 says to replace
the configured value with the measured one. That has not been done, so every figure on this page uses
the configured values.

Capacity says how many bits *fit*, not whether they are *recovered*. At the current default strengths
the benchmark recovered no Payload, even without an attack ([robustness](robustness.md)). A Payload that
fits is not yet a Payload that can be extracted.

## How capacity is computed

```
capacity_bits  = floor(duration_s * net_bit_rate)  - overhead     (never below zero)
required_bits  = coded header + coded (body + 64-bit tag)         (Reed-Solomon expansion included)
fits           = required_bits <= capacity_bits
min_duration_s = shortest duration whose capacity holds required_bits
```

- The overhead term is zero today. The header and tag are part of `required_bits`.
- When the sample rate is known, the physical slot count of the `ss-v1` layout is a second limit, and
  the smaller of the two applies. At 44.1 kHz the layout has about 340, 170, and 86 slots per second
  for `light`, `standard`, and `robust` (21.5 frames per second, 1,022 coefficients per frame, divided
  by the spreading factor). These are above the configured rates, so the configured rate is the
  binding limit at 44.1 kHz. At 8 kHz the layout has about 40 slots per second at `standard`, below
  the configured 100, so the physical limit binds and the minimum durations in the table below are
  longer for low sample rates.
- The estimate is for **one copy** of the encoded Payload. Extra copies fill the rest of longer audio
  and raise the recovery rate after an attack, but they are not needed to fit.
- For images the estimate assumes the *uncompressed* body unless the caller gives the compressed
  size. Compression usually makes the real Payload smaller. An image that does not compress (noise)
  can come out slightly larger than the estimate. The Worker repeats the check on the decoded audio
  and the real encoded length before embedding, and fails the Job with `insufficient_capacity` when
  it does not fit.

The API exposes this as `POST /capacity` ([OpenAPI](openapi.yaml)). It returns the capacity in bits,
the required bits, a `fits` flag, and the minimum duration. A Job that does not fit is rejected with
HTTP 422 and the code `insufficient_capacity`.

## Minimum audio duration per Payload

Computed with `watermark_core.capacity` for 44.1 kHz audio and the configured rates above, and rounded
to 0.1 seconds. "Required bits" includes header, tag, and ECC, so it is larger than the Payload.

| Payload | Body | Required bits (light / standard / robust) | Minimum duration (light / standard / robust) |
|---|---|---|---|
| Reference_ID (Reference_Mode) | 64 bits | 472 / 552 / 688 | 2.4 s / 5.5 s / 13.8 s |
| Text, 16 bytes | 128 bits | 552 / 680 / 880 | 2.8 s / 6.8 s / 17.6 s |
| Text, 256 bytes (maximum) | 2,048 bits | 3,112 / 4,520 / 6,696 | 15.6 s / 45.2 s / 133.9 s |
| Image 32 x 32, 1-bit, uncompressed | 1,024 bits | 1,752 / 2,472 / 3,600 | 8.8 s / 24.7 s / 72.0 s |
| Image 64 x 64, 1-bit, uncompressed | 4,096 bits | 5,848 / 8,616 / 12,904 | 29.2 s / 86.2 s / 258.1 s |
| Image 64 x 64, 8-bit grey, uncompressed | 32,768 bits | 44,072 / 65,960 / 99,792 | 220.4 s / 659.6 s / 1,995.8 s |

The example from the requirements: an uncompressed 1-bit 64 by 64 image holds 4,096 bits, and at
100 bit/s needs about 41 seconds before overhead. With header, tag, and the `standard` ECC expansion
the Capacity_Estimator asks for 8,616 bits, about 86 seconds. Compression shortens this for images
with large flat areas. The compressor is lossless, so a noisy image does not shrink.

Capacity for a given file, from the table of configured rates:

| Audio duration | `light` | `standard` | `robust` |
|---|---|---|---|
| 10 s | 2,000 bits | 1,000 bits | 500 bits |
| 30 s | 6,000 bits | 3,000 bits | 1,500 bits |
| 60 s | 12,000 bits | 6,000 bits | 3,000 bits |
| 3 min | 36,000 bits | 18,000 bits | 9,000 bits |
| 5 min | 60,000 bits | 30,000 bits | 15,000 bits |

Read the table with the Payload table: a 3-minute song at `standard` holds 18,000 coded bits, which
fits a 64 x 64 1-bit image (8,616) but not an 8-bit grey one (65,960).

## Size limits that apply before capacity

| Limit | Default | Setting | Result when exceeded |
|---|---|---|---|
| Audio upload | 100 MB | `MAX_AUDIO_BYTES` | HTTP 413 |
| Image upload (embedded mode) | 5 MB | `MAX_IMAGE_BYTES` | HTTP 413 |
| Image width or height (embedded mode) | 512 pixels | `MAX_IMAGE_DIM` | HTTP 422 |
| Image upload (Reference_Mode) | 25 MB | `MAX_REFERENCE_IMAGE_BYTES` | HTTP 413 |
| Text Payload | 1 to 256 bytes of UTF-8 | fixed | HTTP 422 |
| Header image size field | 4,095 pixels per side | fixed | `invalid_payload` |

In practice, capacity is the tighter limit for images. An uncompressed 512 x 512 1-bit image is
262,144 bits of body and needs 524,712 coded bits, which is about 5,250 seconds (87 minutes) of audio
at `standard`. Compression helps only when the image has large flat areas.

## Reference_Mode trade-offs

In Reference_Mode the audio carries only a random 64-bit Reference_ID, and the full-resolution image
is stored in the Object_Store. The details (retention, deletion, size cap) are in
[reference-mode](reference-mode.md). The trade-off in short:

| | Embedded image (embedded mode) | Reference_Mode |
|---|---|---|
| What the audio carries | The compressed image | A 64-bit identifier |
| Shortest audio at `standard` | 24.7 s (32 x 32, 1-bit) to hundreds of seconds | 5.5 s, for any image |
| Image quality | Small, reduced (1-bit, palette, or 8-bit grey), at most 512 x 512 by default | Full resolution, up to 25 MB |
| Needs the Platform to extract | **No.** The image is in the audio, and the audio and key are enough. | **Yes.** The Platform must still hold the stored image and the `references` row. |
| Image after audio attacks | Only as good as the bits that survive. A failed ECC loses the image. | The audio carries only 64 bits, so for the same audio there is room for more copies and a more robust profile. The image itself is safe in storage. Measured recovery is in [robustness](robustness.md). |
| Who can get the image | Anyone who has the audio and the key | Only the owner, and only when the extraction is `verified` |
| Retention | Lives as long as the audio | `REFERENCE_RETENTION_DAYS` (365 by default), or until the owner deletes it |
| Cost | None beyond the Job | Storage of the image, and loss of the image if the retention ends |

Choose Reference_Mode when the audio is short, the image is large or detailed, or you want a small
and robust marker. Choose embedded mode when the proof must work without the Platform (for example in
a dispute where the service no longer exists), and the image is small enough to fit.

After deletion or expiry, the Reference_ID in existing audio no longer resolves to an image. The audio
stays watermarked, and extraction still reports the Reference_ID, but there is no image behind it.
