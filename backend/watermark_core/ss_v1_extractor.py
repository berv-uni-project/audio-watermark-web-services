"""The ``ss-v1`` Extractor (Requirements 6.11, 6.12, 8.1 to 8.4, 8.8, 8.9).

It mirrors the layout of :mod:`watermark_core.ss_v1` (frames, band, coefficient stream, slots,
keyed chips, preamble followed by the coded bits, whole copies along the timeline).

Steps:

1. **Mono mix.** Every channel carries the same bits, so the channels are averaged.
2. **Synchronisation search (Requirement 8.8).** Cropping or shifting moves the frame grid by
   an unknown number of samples and moves the slot grid by an unknown number of coefficients.
   For each frame offset the coefficient stream is built and correlated with the keyed
   preamble template. The correlation is normalised to a z-score (each coefficient is weighted
   by the inverse variance of its frame, so loud passages count less). The first z-score above
   a threshold that grows with the number of trials wins, and the neighbouring offsets are
   checked for a better peak. A wrong key gives a different template, so nothing is found.
3. **Copy length.** The header of one copy, or of several copies that a period search
   suggests, is decoded. Its length field gives the exact copy length.
4. **Soft-decision combination (Requirement 8.9).** The correlation of every slot with its keyed
   chips is summed over all complete copies, then hard decisions go to the Watermark_Codec.
5. **Status (Requirements 8.1 to 8.3).** ``verified`` when the Integrity_Tag matches,
   ``unverified`` when ECC and header succeed but the tag does not, ``not_found`` otherwise.

With the original audio the Extractor aligns it by cross-correlation, removes it (after a gain
fit) and extracts from the residual. The host then no longer disturbs the correlation, and the
frame offset is known, so no offset search is needed. If that fails, the blind path still runs.

The Extractor needs the spreading factor and the ECC rate of the profile that embedded the
Payload. They are profile settings and are not stored in the audio.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
from scipy import signal

from .codec import HEADER_CODED_BITS, Payload, decode, encode, stream_length_bits
from .errors import DecodeFailed, WatermarkError
from .key_derivation import DerivedKeys
from .profiles import DEFAULT_PROFILE_NAME, RobustnessProfile, get_profile
from .ss_v1 import ALGORITHM_ID, chip_matrix, preamble_bits
from .ss_v1_layout import PREAMBLE_BITS, make_layout
from .types import AudioBuffer, ExtractResult, ExtractStatus

#: Seconds from the start of the audio in which the blind search looks for a preamble.
SYNC_SPAN_S = 12.0

#: Threshold floor for the z-score of the preamble correlation.
_MIN_THRESHOLD = 4.5

#: Number of strongest preamble hits that are tried in order.
_SYNC_CANDIDATES = 3

#: Number of period candidates that are tried when one copy does not decode alone.
_PERIOD_CANDIDATES = 4

#: Estimate reported when nothing was found: random bits err half of the time.
_NO_SIGNAL_BER = 0.5

_VARIANCE_FLOOR = 1e-12
_RELATIVE_VARIANCE_FLOOR = 1e-6


@dataclass(frozen=True)
class _Stream:
    """Weighted coefficient stream: ``values`` is ``coefficient / variance`` per coefficient."""

    values: np.ndarray
    weights: np.ndarray


@dataclass(frozen=True)
class _Sync:
    """A preamble hit: frame ``offset`` in samples, coefficient position ``position``."""

    offset: int
    position: int
    score: float


@dataclass(frozen=True)
class _Outcome:
    """Result of one decoding pass."""

    result: ExtractResult
    found_sync: bool


def _spectral_stream(
    mono: np.ndarray, offset: int, sample_rate: int, spreading_factor: int
) -> _Stream | None:
    """Return the weighted coefficient stream of ``mono`` from ``offset``, or None if too short."""
    layout = make_layout(sample_rate, max(0, mono.size - offset), spreading_factor)
    if layout.frame_count == 0:
        return None
    covered = layout.frame_count * layout.frame_len
    frames = mono[offset : offset + covered].reshape(layout.frame_count, layout.frame_len)
    band = np.fft.rfft(frames, axis=1, norm="ortho")[:, layout.bin_low : layout.bin_high]
    coefficients = np.concatenate([band.real, band.imag], axis=1)
    variance = np.mean(coefficients**2, axis=1)
    floor = max(_VARIANCE_FLOOR, _RELATIVE_VARIANCE_FLOOR * float(np.mean(variance)))
    weight = 1.0 / np.maximum(variance, floor)
    values = (coefficients * weight[:, None]).ravel()
    weights = np.repeat(weight, layout.coeffs_per_frame)
    return _Stream(values, weights)


def _z_series(stream: _Stream, template: np.ndarray) -> np.ndarray:
    """Return the z-score of the template correlation at every coefficient position."""
    length = template.size
    correlation = signal.fftconvolve(stream.values, template[::-1], mode="valid")
    cumulative = np.concatenate([[0.0], np.cumsum(stream.weights)])
    window = cumulative[length:] - cumulative[:-length]
    return correlation / np.sqrt(np.maximum(window, _VARIANCE_FLOOR))


def _threshold(trials: int) -> float:
    return max(_MIN_THRESHOLD, math.sqrt(2.0 * math.log(max(trials, 2))))


class _Combiner:  # pylint: disable=too-few-public-methods
    """Soft-decision combination of whole copies on a slot grid."""

    def __init__(self, slots: np.ndarray, keys: DerivedKeys, spreading_factor: int) -> None:
        self._slots = slots
        self._keys = keys
        self._spreading_factor = spreading_factor
        self._chips = np.zeros((0, spreading_factor))

    @property
    def total_slots(self) -> int:
        """Number of slots on the grid."""
        return int(self._slots.shape[0])

    def soft(self, starts: list[int], length: int) -> np.ndarray | None:
        """Sum the chip correlations of every complete copy that starts at one of ``starts``."""
        if self._chips.shape[0] < length:
            self._chips = chip_matrix(self._keys, length, self._spreading_factor)
        chips = self._chips[:length]
        usable = [s for s in starts if 0 <= s and s + length <= self.total_slots]
        if not usable:
            return None
        total = np.zeros(length)
        for start in usable:
            total += np.einsum("ij,ij->i", self._slots[start : start + length], chips)
        return total


@dataclass(frozen=True)
class _SlotGrid:
    """Slot combiner, preamble z-score per slot, and the slot of the first preamble hit."""

    combiner: _Combiner
    scores: np.ndarray
    first_slot: int


def _hard(soft: np.ndarray) -> np.ndarray:
    return (soft > 0).astype(np.uint8)


class SpreadSpectrumExtractor:  # pylint: disable=too-few-public-methods
    """``ss-v1`` Extractor."""

    algorithm_id = ALGORITHM_ID

    def __init__(self, sync_span_s: float = SYNC_SPAN_S) -> None:
        if not math.isfinite(sync_span_s) or sync_span_s <= 0:
            raise ValueError("sync_span_s must be positive")
        self._sync_span_s = sync_span_s

    def extract(
        self,
        audio: AudioBuffer,
        keys: DerivedKeys,
        original: AudioBuffer | None = None,
        profile: RobustnessProfile | None = None,
    ) -> ExtractResult:
        """Extract the Payload from ``audio``.

        ``profile`` must have the spreading factor and ECC rate that were used to embed. The
        optional ``original`` (the audio before embedding) improves recovery. The result is never
        an exception for "no watermark": that is status ``not_found``, with a BER estimate
        and a corrected-symbol count of 0.
        """
        profile = profile or get_profile(DEFAULT_PROFILE_NAME)
        mono = np.mean(audio.samples, axis=0)
        best: _Outcome | None = None

        if original is not None and original.sample_rate == audio.sample_rate:
            outcome = self._with_original(mono, original, audio.sample_rate, keys, profile)
            if outcome is not None:
                if outcome.result.status is not ExtractStatus.NOT_FOUND:
                    return outcome.result
                best = outcome

        outcome = self._blind(mono, audio.sample_rate, keys, profile)
        if best is None or outcome.result.status is not ExtractStatus.NOT_FOUND:
            return outcome.result
        return best.result if best.found_sync and not outcome.found_sync else outcome.result

    # -- search -------------------------------------------------------------------------------

    def _with_original(
        self,
        mono: np.ndarray,
        original: AudioBuffer,
        sample_rate: int,
        keys: DerivedKeys,
        profile: RobustnessProfile,
    ) -> _Outcome | None:
        aligned = _remove_original(mono, np.mean(original.samples, axis=0))
        if aligned is None:
            return None
        residual, shift = aligned
        layout = make_layout(sample_rate, residual.size, profile.spreading_factor)
        offset = (-shift) % layout.frame_len
        template = self._template(keys, profile)
        syncs = self._scan(residual, sample_rate, profile, template, [offset])
        return self._recover_any(residual, sample_rate, syncs, template, keys, profile)

    def _blind(
        self, mono: np.ndarray, sample_rate: int, keys: DerivedKeys, profile: RobustnessProfile
    ) -> _Outcome:
        layout = make_layout(sample_rate, mono.size, profile.spreading_factor)
        template = self._template(keys, profile)
        span = int(self._sync_span_s * sample_rate)
        minimum = (template.size // max(layout.coeffs_per_frame, 1) + 3) * layout.frame_len
        head = mono[: max(span, minimum) + layout.frame_len]
        offsets = list(range(layout.frame_len))
        syncs = self._scan(head, sample_rate, profile, template, offsets)
        return self._recover_any(mono, sample_rate, syncs, template, keys, profile)

    def _recover_any(  # noqa: PLR0913
        self,
        mono: np.ndarray,
        sample_rate: int,
        syncs: list[_Sync],
        template: np.ndarray,
        keys: DerivedKeys,
        profile: RobustnessProfile,
    ) -> _Outcome:
        """Try the preamble hits in order of strength; the first that decodes wins."""
        best = _Outcome(_not_found(_NO_SIGNAL_BER), False)
        for sync in syncs:
            outcome = self._recover(mono, sample_rate, sync, template, keys, profile)
            if outcome.result.status is not ExtractStatus.NOT_FOUND:
                return outcome
            if outcome.result.ber_estimate < best.result.ber_estimate or not best.found_sync:
                best = outcome
        return best

    @staticmethod
    def _template(keys: DerivedKeys, profile: RobustnessProfile) -> np.ndarray:
        signs = preamble_bits(keys).astype(np.float64) * 2.0 - 1.0
        chips = chip_matrix(keys, PREAMBLE_BITS, profile.spreading_factor)
        return (signs[:, None] * chips).ravel()

    @staticmethod
    def _scan(
        mono: np.ndarray,
        sample_rate: int,
        profile: RobustnessProfile,
        template: np.ndarray,
        offsets: list[int],
    ) -> list[_Sync]:
        """Return the best preamble hits over all ``offsets``, strongest first.

        Every offset is probed, because the first score above the threshold can be a chance
        peak at a wrong offset. The strongest few are kept and tried in order.
        """
        factor = profile.spreading_factor
        first = _spectral_stream(mono, offsets[0], sample_rate, factor)
        if first is None or first.values.size < template.size:
            return []
        # The acceptance floor must not grow with the audio length: a longer signal only adds
        # copies, so it must never hide a preamble that a shorter cut shows. A chance peak is
        # rejected later, because the header and the Integrity_Tag have to decode.
        threshold = _MIN_THRESHOLD

        def probe(offset: int) -> _Sync | None:
            stream = _spectral_stream(mono, offset, sample_rate, factor)
            if stream is None or stream.values.size < template.size:
                return None
            z = _z_series(stream, template)
            position = int(np.argmax(z))
            return _Sync(offset, position, float(z[position]))

        hits: list[_Sync] = []
        for offset in offsets:
            hit = probe(offset)
            if hit is not None and hit.score >= threshold:
                hits.append(hit)
        hits.sort(key=lambda h: (-h.score, h.offset))
        return hits[:_SYNC_CANDIDATES]

    # -- recovery -----------------------------------------------------------------------------

    def _recover(  # noqa: PLR0913
        self,
        mono: np.ndarray,
        sample_rate: int,
        sync: _Sync,
        template: np.ndarray,
        keys: DerivedKeys,
        profile: RobustnessProfile,
    ) -> _Outcome:
        grid = _slot_grid(mono, sample_rate, sync, template, keys, profile.spreading_factor)
        if grid is None:
            return _Outcome(_not_found(_NO_SIGNAL_BER), False)

        header_slots = PREAMBLE_BITS + HEADER_CODED_BITS
        sync_ber = _NO_SIGNAL_BER
        for starts in self._start_candidates(
            grid.first_slot, grid.scores, grid.combiner.total_slots, header_slots
        ):
            soft = grid.combiner.soft(starts, header_slots)
            if soft is None:
                continue
            sync_ber = min(sync_ber, _preamble_ber(soft, keys))
            copy_length = self._copy_length(soft, profile)
            if copy_length is None:
                continue
            outcome = self._decode_copies(
                grid.combiner, grid.first_slot, copy_length, keys, profile
            )
            if outcome is not None:
                return _Outcome(outcome, True)
        return _Outcome(_not_found(sync_ber), True)

    @staticmethod
    def _start_candidates(
        first_slot: int, scores: np.ndarray, total: int, header_slots: int
    ) -> Iterator[list[int]]:
        """Yield sets of copy start slots to try: the hit alone, then pooled period guesses."""
        yield [first_slot]
        ranked: list[tuple[float, int]] = []
        for period in range(header_slots, total):
            positions = np.arange(first_slot % period, scores.size, period)
            if positions.size < 2:
                break
            ranked.append((float(scores[positions].sum() / math.sqrt(positions.size)), period))
        ranked.sort(reverse=True)
        for _, period in ranked[:_PERIOD_CANDIDATES]:
            yield list(range(first_slot % period, total, period))

    @staticmethod
    def _copy_length(soft: np.ndarray, profile: RobustnessProfile) -> int | None:
        """Decode the header from combined soft values and return the copy length in slots."""
        try:
            coded = stream_length_bits(_hard(soft[PREAMBLE_BITS:]), profile.ecc_rate)
        except WatermarkError:
            return None
        return PREAMBLE_BITS + coded

    @staticmethod
    def _decode_copies(
        combiner: _Combiner,
        first_slot: int,
        copy_length: int,
        keys: DerivedKeys,
        profile: RobustnessProfile,
    ) -> ExtractResult | None:
        starts = list(range(first_slot % copy_length, combiner.total_slots, copy_length))
        soft = combiner.soft(starts, copy_length)
        if soft is None:
            return None
        bits = _hard(soft[PREAMBLE_BITS:])
        try:
            payload = decode(bits, keys, profile.ecc_rate)
        except DecodeFailed:
            return None
        ber = _ber_before_ecc(soft, bits, payload, keys, profile)
        status = ExtractStatus.VERIFIED if payload.verified else ExtractStatus.UNVERIFIED
        return ExtractResult(
            status, payload.payload_type, payload.data, ber, payload.corrected_symbols
        )


def _slot_grid(
    mono: np.ndarray,
    sample_rate: int,
    sync: _Sync,
    template: np.ndarray,
    keys: DerivedKeys,
    factor: int,
) -> _SlotGrid | None:
    """Return the slot grid of the stream that starts at the preamble hit ``sync``."""
    stream = _spectral_stream(mono, sync.offset, sample_rate, factor)
    if stream is None:
        return None
    phase, first_slot = sync.position % factor, sync.position // factor
    total = (stream.values.size - phase) // factor
    slots = stream.values[phase : phase + total * factor].reshape(total, factor)
    scores = _z_series(stream, template)[phase::factor]
    return _SlotGrid(_Combiner(slots, keys, factor), scores, first_slot)


def _preamble_ber(soft: np.ndarray, keys: DerivedKeys) -> float:
    errors = int(np.count_nonzero(_hard(soft[:PREAMBLE_BITS]) != preamble_bits(keys)))
    return errors / PREAMBLE_BITS


def _ber_before_ecc(
    soft: np.ndarray,
    bits: np.ndarray,
    payload: Payload,
    keys: DerivedKeys,
    profile: RobustnessProfile,
) -> float:
    """Estimate the bit error rate of the combined hard decisions, before ECC correction.

    The 32 preamble bits are known. When the tag matched, the corrected stream is known too,
    by encoding the Payload again, and all its bits are compared.
    """
    errors = int(np.count_nonzero(_hard(soft[:PREAMBLE_BITS]) != preamble_bits(keys)))
    compared = PREAMBLE_BITS
    if payload.verified:
        try:
            expected = encode(Payload(payload.payload_type, payload.data), keys, profile.ecc_rate)
        except WatermarkError:
            expected = np.zeros(0, dtype=np.uint8)
        count = min(expected.size, bits.size)
        errors += int(np.count_nonzero(bits[:count] != expected[:count]))
        compared += count
    return min(1.0, errors / compared)


def _not_found(ber: float) -> ExtractResult:
    return ExtractResult(ExtractStatus.NOT_FOUND, None, None, ber, 0)


def _remove_original(mono: np.ndarray, reference: np.ndarray) -> tuple[np.ndarray, int] | None:
    """Align ``reference`` to ``mono``, remove it, and return the residual and the shift.

    The shift ``c`` satisfies ``mono[t] ~ g * reference[t + c]``. Samples without a match are
    zero in the residual. Returns None when the signals do not overlap.
    """
    if mono.size == 0 or reference.size == 0:
        return None
    correlation = signal.correlate(reference, mono, mode="full", method="fft")
    lags = signal.correlation_lags(reference.size, mono.size, mode="full")
    shift = int(lags[int(np.argmax(correlation))])
    begin = max(0, -shift)
    end = min(mono.size, reference.size - shift)
    if end <= begin:
        return None
    segment = mono[begin:end]
    matched = reference[begin + shift : end + shift]
    energy = float(np.dot(matched, matched))
    gain = float(np.dot(segment, matched)) / energy if energy > 0 else 0.0
    residual = np.zeros_like(mono)
    residual[begin:end] = segment - gain * matched
    return residual, shift
