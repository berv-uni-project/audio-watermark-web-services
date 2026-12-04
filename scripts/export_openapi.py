"""Write the API's OpenAPI schema to ``docs/openapi.yaml`` (Requirement 12.3).

Usage (from the repository root, with the backend virtualenv active)::

    python scripts/export_openapi.py            # write docs/openapi.yaml
    python scripts/export_openapi.py --check    # exit 1 if the committed file is out of date

The app is built with fixed placeholder settings, so the output does not depend on the caller's
environment and nothing connects to a database, Redis or S3.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "docs" / "openapi.yaml"

#: Values the schema does not depend on. They only have to pass settings validation.
_PLACEHOLDER_ENV = {
    "DATABASE_URL": "postgresql://schema@localhost/schema",
    "REDIS_URL": "redis://localhost:6379/0",
    "TOKEN_ISSUER": "https://issuer.invalid/",
    "TOKEN_AUDIENCE": "schema",
    "TOKEN_JWKS_URL": "https://issuer.invalid/.well-known/jwks.json",
    "S3_BUCKET": "schema",
    "DEBUG": "true",
    "LOG_LEVEL": "CRITICAL",
}
#: Variables that would change validation or app construction if the caller had set them.
_CLEARED_ENV = ("S3_INTERNAL_ENDPOINT", "S3_PUBLIC_ENDPOINT", "AWS_CA_BUNDLE", "SECRET_KEY")


def build_schema() -> dict:
    """Return the OpenAPI document of a freshly built app."""
    sys.path.insert(0, str(ROOT / "backend"))
    for name in _CLEARED_ENV:
        os.environ.pop(name, None)
    os.environ.update(_PLACEHOLDER_ENV)

    from api.app import create_app  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    from api.settings import load_settings  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    return create_app(load_settings()).openapi()


def render(schema: dict) -> str:
    """Serialise the schema as YAML with a stable key order."""
    return yaml.safe_dump(schema, sort_keys=False, allow_unicode=True)


def main(argv: list[str] | None = None) -> int:
    """Entry point. Returns the process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--check", action="store_true", help="fail if the file differs")
    args = parser.parse_args(argv)

    content = render(build_schema())
    if args.check:
        current = args.output.read_text(encoding="utf-8") if args.output.exists() else None
        if current != content:
            print(f"{args.output} is out of date. Run scripts/export_openapi.py.", file=sys.stderr)
            return 1
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
