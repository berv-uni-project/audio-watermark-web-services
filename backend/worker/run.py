"""Worker launcher with SIGTERM warm shutdown and a grace period (Requirement 2.9).

``python -m worker.run`` starts ``celery -A worker.celery_app worker -Q default`` and, on SIGTERM,
stops taking new tasks and gives running ones ``SHUTDOWN_GRACE_SECONDS`` (default 30) to finish.
Tasks still running after that are stopped. Their message is not acknowledged (late ack), so the
broker redelivers it, and the reaper fails a Job that nobody picks up.

Celery maps SIGTERM to an unbounded warm shutdown unless ``REMAP_SIGTERM=SIGQUIT`` is set before
``billiard`` is imported. Together with ``worker_soft_shutdown_timeout`` (set in
:mod:`worker.celery_app` from the same setting) that gives the bounded grace period. This module
sets the variable first and imports Celery afterwards. Extra arguments go to ``celery worker``.
"""

from __future__ import annotations

import os
import sys

DEFAULT_ARGS = ("-A", "worker.celery_app", "worker", "-Q", "default")


def build_argv(extra: list[str]) -> list[str]:
    """The ``celery`` command line: the defaults, then the caller's extra arguments."""
    return ["celery", *DEFAULT_ARGS, *extra]


def main(argv: list[str] | None = None) -> None:
    """Start the Worker. Does not return until the Worker has stopped."""
    os.environ.setdefault("REMAP_SIGTERM", "SIGQUIT")
    # Imported here on purpose: billiard reads REMAP_SIGTERM when it is first imported.
    from celery.__main__ import main as celery_main  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    sys.argv = build_argv(list(sys.argv[1:] if argv is None else argv))
    celery_main()


if __name__ == "__main__":
    main()
