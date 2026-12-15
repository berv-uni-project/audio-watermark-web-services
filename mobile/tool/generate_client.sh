#!/usr/bin/env bash
# Regenerates the committed API client in mobile/lib/api/generated from ../docs/openapi.yaml
# (Requirement 11.2). The CI client-drift job runs this script and fails when the result differs
# from the committed files, so the output must depend only on the schema and the pinned
# swagger_parser version (dev_dependency in pubspec.yaml, locked in pubspec.lock).
#
# Needs dart on PATH (it ships with Flutter). Run `flutter pub get` in mobile/ first.
# Settings live in mobile/swagger_parser.yaml.
set -euo pipefail

MOBILE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="lib/api/generated"

cd "${MOBILE_DIR}"
[ -f ../docs/openapi.yaml ] || { echo "Schema not found: docs/openapi.yaml" >&2; exit 1; }
command -v dart >/dev/null 2>&1 || { echo "dart is required (it ships with Flutter)." >&2; exit 1; }

# Start from an empty directory so removed endpoints or models leave no stale files.
rm -rf "${OUT_DIR}"
dart run swagger_parser -f swagger_parser.yaml

# The generated style does not follow the app's lint set. Silence lints only (type=lint), so
# analyzer errors and warnings in generated code still fail `flutter analyze`.
find "${OUT_DIR}" -name '*.dart' -print0 | sort -z | while IFS= read -r -d '' file; do
  if ! grep -q '^// ignore_for_file: type=lint$' "${file}"; then
    { head -n 1 "${file}"; echo '// ignore_for_file: type=lint'; tail -n +2 "${file}"; } >"${file}.tmp"
    mv "${file}.tmp" "${file}"
  fi
done

# Use the app's formatter so `dart format --set-exit-if-changed .` passes on generated files.
dart format "${OUT_DIR}" >/dev/null
echo "Generated mobile/${OUT_DIR} from docs/openapi.yaml"
