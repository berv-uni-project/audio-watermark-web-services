# ADR-0008: Capacity-based image size and Reference_Mode (Decision H)

Status: Accepted

## Context

The legacy project fixed the watermark image at 64 by 64 pixels. Audio length and robustness
settings decide how many bits fit, so a fixed size either wastes long audio or fails on short audio.

## Decision

Limit the Payload by what the audio can carry. The Capacity_Estimator computes capacity as
`floor(duration * net_bit_rate) - overhead`, and the required bits and minimum duration of a
Payload. A Job that does not fit is rejected with HTTP 422 and code `insufficient_capacity`. Images
are packed losslessly (1-bit, palette up to 256 colours, or 8-bit grey) before ECC.

Two safety caps apply: a default maximum of 512 by 512 pixels and 5 MB for embedded images. The
cap limits decoder work and upload size and is not a capacity guarantee: a 512 by 512 1-bit image
holds 262,144 bits and needs about 2,600 seconds of audio at 100 bits per second.

Reference_Mode is offered as an option. The service stores the full image (up to 25 MB by default)
under the owner's prefix and embeds only a 64-bit Reference_ID.

| Option | Strengths | Weaknesses |
|---|---|---|
| Fixed maximum (previous 64 by 64) | Simple | Arbitrary, wastes long audio |
| Capacity-based limit with compression (chosen) | Limit matches the audio and profile | Large images need long audio |
| Reference_Mode (chosen as option) | Any image size, tiny payload, more robust | Extraction needs the service, images are stored and subject to retention |

## Consequences

- Reference_Mode extraction needs the platform. An image embedded directly can be extracted without
  a stored copy.
- The stored image is returned only when the extraction status is `verified`.
- Reference_Mode images are kept 365 days by default and deleted on request.

Related requirements: 16.

Capacity table, example sizes, and the full trade-off: [capacity](../capacity.md). Reference_Mode
details: [reference-mode](../reference-mode.md).
