"""Hypothesis profiles and the example-count helper shared by the heavy property tests.

``ci`` runs 100 examples per test. ``dev`` (the default) runs fewer so each slow test file
finishes in about 1 to 3 minutes. Select a profile with the ``HYPOTHESIS_PROFILE`` env var.
"""

import os

from hypothesis import settings

CI_EXAMPLES = 100
DEV_EXAMPLES = 40
MIN_DEV_EXAMPLES = 10


def register_profiles() -> None:
    """Register the ``ci`` and ``dev`` profiles and load the one named by the environment."""
    settings.register_profile("ci", max_examples=CI_EXAMPLES, deadline=None)
    settings.register_profile("dev", max_examples=DEV_EXAMPLES, deadline=None)
    settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


def examples(scale: float = 1.0) -> int:
    """Example count for a heavy test: the profile's count, scaled down outside ``ci``.

    ``ci`` always returns the full profile count (100). Other profiles return the profile count
    times ``scale``, never fewer than ``MIN_DEV_EXAMPLES``.
    """
    base = settings.default.max_examples
    if base >= CI_EXAMPLES:
        return base
    return max(MIN_DEV_EXAMPLES, int(base * scale))
