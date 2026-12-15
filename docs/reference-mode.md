# Reference_Mode

In Reference_Mode the audio carries only a random 64-bit Reference_ID. The full-resolution image
is stored in the Object_Store under the owner's prefix (`references/<owner>/`), and a row in the
`references` table links the Reference_ID to it.

- **Extraction needs the Platform.** The audio does not hold the image. Without the stored copy
  and the `references` row, only the identifier can be recovered. An image embedded directly
  (embedded mode) can be extracted from the audio alone, with no stored copy.
- **Download is gated.** The API returns a time-limited download URL for the stored image only
  when the extraction status is `verified`. For any other status it returns no image.
- **Size.** Images up to `MAX_REFERENCE_IMAGE_BYTES` (default 25 MB) are accepted, with no
  pixel-dimension cap below the decoder's safe limit.
- **Retention.** A stored image is kept for `REFERENCE_RETENTION_DAYS` (default 365). The owner
  can delete it earlier with `DELETE /references/{id}`. After deletion or expiry the Reference_ID
  in existing audio no longer resolves to an image.
- **Trade-off.** The payload is tiny, so it fits short audio and leaves room for repeated copies
  and a more robust profile ([measured robustness](robustness.md)). The cost
  is dependence on the Platform's storage and on retention. The full comparison with embedded mode
  and the capacity table are in [capacity](capacity.md#reference_mode-trade-offs).
