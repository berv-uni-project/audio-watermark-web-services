#!/usr/bin/env python3
"""Run the infrastructure checks: fmt -check, validate and test (Requirement 18.24).

Usage: python scripts/infra_test.py [--terraform terraform|tofu] [--module NAME ...]

No AWS credentials are needed. Providers are mocked or configured offline in the *.tftest.hcl
files. `init -backend=false` downloads providers, so the first run needs network access.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess  # noqa: S404
import sys
from pathlib import Path

INFRA = Path(__file__).resolve().parent.parent / "infra"


def targets(only: list[str]) -> list[Path]:
    dirs = sorted(p.parent for p in (INFRA / "modules").glob("*/main.tf"))
    dirs += [INFRA / "stack", INFRA / "bootstrap"]
    if only:
        dirs = [d for d in dirs if d.name in only]
    return dirs


def run(tf: str, args: list[str], cwd: Path) -> bool:
    print(f"\n$ {tf} {' '.join(args)}   [{cwd.relative_to(INFRA.parent)}]", flush=True)
    env = {**os.environ, "TF_IN_AUTOMATION": "1", "TF_INPUT": "0"}
    result = subprocess.run([tf, *args], cwd=cwd, env=env, check=False)  # noqa: S603
    return result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--terraform", default=os.environ.get("TERRAFORM", "terraform"))
    parser.add_argument("--module", action="append", default=[], help="limit to a directory name")
    opts = parser.parse_args()
    tf = shutil.which(opts.terraform)
    if tf is None:
        print(f"{opts.terraform} not found on PATH", file=sys.stderr)
        return 2

    failures: list[str] = []
    if not run(tf, ["fmt", "-check", "-recursive", "-diff"], INFRA):
        failures.append("fmt -check")
    for directory in targets(opts.module):
        name = directory.relative_to(INFRA).as_posix()
        steps = [
            ("init", ["init", "-backend=false", "-input=false"]),
            ("validate", ["validate"]),
        ]
        if (directory / "tests").is_dir():
            steps.append(("test", ["test"]))
        for step, args in steps:
            if not run(tf, args, directory):
                failures.append(f"{name}: {step}")
                if step == "init":
                    break

    print("\n" + "=" * 60)
    if failures:
        print("FAILED:\n  " + "\n  ".join(failures))
        return 1
    print("infra checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
