"""Repository check: technologies removed in the modernisation must not reappear.

Scans git-tracked files only. ADR removal notes (``docs/adr/``) are allowed to name the removed
technologies. The Kiro spec folder and the steering file (updated by a separate task) are out of
scope, as is this file.

**Validates: Requirements 12.10, 14.9, 17.11**
"""

from __future__ import annotations

import re
import subprocess  # noqa: S404
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
THIS_FILE = Path(__file__).resolve()

REMOVED_PATTERN = re.compile(
    r"django|rest[_ -]?framework|rabbitmq|amqp|firebase|minio|gitlab[-_.]ci",
    re.IGNORECASE,
)

ALLOWED_PREFIXES = (
    "docs/adr/",
    ".kiro/specs/",
    ".kiro/steering/",
)

REMOVED_PATHS = (
    ".gitlab-ci.yml",
    "manage.py",
    "web_services",
    "audio_watermark_web_services",
)


def _tracked_files() -> list[str]:
    result = subprocess.run(  # noqa: S603
        ["git", "ls-files", "-z"],  # noqa: S607
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    )
    names = result.stdout.decode("utf-8").split("\0")
    return [name for name in names if name]


def _is_scanned(name: str) -> bool:
    path = (REPO_ROOT / name).resolve()
    if path == THIS_FILE or not path.is_file():
        return False
    return not name.startswith(ALLOWED_PREFIXES)


def _read_text(path: Path) -> str | None:
    data = path.read_bytes()
    if b"\0" in data:
        return None
    return data.decode("utf-8", errors="ignore")


def find_removed_references(names: list[str]) -> list[str]:
    """Return ``path:line: text`` entries for each reference to a removed technology."""
    findings: list[str] = []
    for name in names:
        if not _is_scanned(name):
            continue
        text = _read_text(REPO_ROOT / name)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if REMOVED_PATTERN.search(line):
                findings.append(f"{name}:{number}: {line.strip()[:100]}")
    return findings


def test_no_removed_technology_references() -> None:
    """No tracked file outside the allowed folders names a removed technology."""
    findings = find_removed_references(_tracked_files())
    assert not findings, "Removed technologies referenced:\n" + "\n".join(findings)


@pytest.mark.parametrize("removed", REMOVED_PATHS)
def test_removed_paths_are_absent(removed: str) -> None:
    """Removed legacy files and folders stay deleted."""
    assert not (REPO_ROOT / removed).exists()


def test_detector_flags_known_names() -> None:
    """The pattern matches each removed technology and ignores the current stack."""
    for sample in ("Django", "django-rest-framework", "RabbitMQ", "firebase_admin", "MinIO"):
        assert REMOVED_PATTERN.search(sample), sample
    assert REMOVED_PATTERN.search(".gitlab-ci.yml")
    assert not REMOVED_PATTERN.search("FastAPI with Celery on Redis")
