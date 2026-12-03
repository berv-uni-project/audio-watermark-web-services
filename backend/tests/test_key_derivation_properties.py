"""Property test for key derivation (Requirements 6.2 and 6.3)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st
from watermark_core.key_derivation import derive

_MIN_KEY_BYTES = 16  # 128 bits, Requirement 6.3.

_keys = st.text(min_size=1, max_size=64)


def _char_sum(key: str) -> int:
    return sum(ord(c) for c in key)


@st.composite
def _equal_sum_pairs(draw: st.DrawFn) -> tuple[str, str]:
    """Two different keys with the same sum of character codes."""
    alphabet = st.characters(min_codepoint=33, max_codepoint=0x2FF)
    base = draw(st.text(alphabet=alphabet, min_size=2, max_size=32))
    if draw(st.booleans()):
        # Permutation (anagram) of the same characters.
        chars = list(base)
        permuted = draw(st.permutations(chars))
        other = "".join(permuted)
    else:
        # Move one code point from one position to another: the sum is unchanged.
        i, j = draw(st.tuples(st.integers(0, len(base) - 1), st.integers(0, len(base) - 1)))
        chars = list(base)
        if i == j or ord(chars[i]) >= 0x2FF or ord(chars[j]) <= 33:
            chars = list(reversed(chars))
            other = "".join(chars)
        else:
            chars[i] = chr(ord(chars[i]) + 1)
            chars[j] = chr(ord(chars[j]) - 1)
            other = "".join(chars)
    return base, other


# Feature: watermark-platform-modernisation, Property 4: Key derivation is deterministic and not a character-code sum  # noqa: E501
# Validates: Requirements 6.2, 6.3
@settings(max_examples=200, deadline=None)
@given(key=_keys)
def test_derivation_is_deterministic(key: str) -> None:
    first, second = derive(key), derive(key)
    assert first == second
    for stream in (b"", b"payload"):
        a = first.generator(stream).bytes(64)
        b = second.generator(stream).bytes(64)
        assert a == b


# Feature: watermark-platform-modernisation, Property 4: Key derivation is deterministic and not a character-code sum  # noqa: E501
# Validates: Requirements 6.2, 6.3
@settings(max_examples=200, deadline=None)
@given(pair=_equal_sum_pairs())
def test_equal_character_sums_give_different_keys(pair: tuple[str, str]) -> None:
    key_a, key_b = pair
    assert _char_sum(key_a) == _char_sum(key_b)
    if key_a == key_b:
        return  # Identical keys are covered by the determinism property.
    keys_a, keys_b = derive(key_a), derive(key_b)
    assert keys_a != keys_b
    assert keys_a.seed != keys_b.seed
    assert keys_a.mac_key != keys_b.mac_key
    assert keys_a.sync_key != keys_b.sync_key
    assert keys_a.generator().bytes(32) != keys_b.generator().bytes(32)


# Feature: watermark-platform-modernisation, Property 4: Key derivation is deterministic and not a character-code sum  # noqa: E501
# Validates: Requirements 6.2, 6.3
@settings(max_examples=200, deadline=None)
@given(key=_keys)
def test_derived_keys_are_long_enough_and_independent(key: str) -> None:
    derived = derive(key)
    parts = (derived.seed, derived.mac_key, derived.sync_key)
    assert all(len(part) >= _MIN_KEY_BYTES for part in parts)
    assert len(set(parts)) == 3
