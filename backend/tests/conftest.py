"""Pytest configuration: load the Hypothesis profile (``HYPOTHESIS_PROFILE``, default ``dev``)."""

from _hypothesis import register_profiles

register_profiles()
