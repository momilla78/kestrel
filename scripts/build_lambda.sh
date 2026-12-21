#!/usr/bin/env bash
# Builds build/lambda/ for Terraform's archive_file: the package, the profile directory
# (criteria.md, profile.yaml, companies.yaml) and PyYAML for the Lambda runtime (Python 3.11,
# arm64), installed from the hashed requirements.txt. boto3 is already in the runtime.
#
# The profile directory is $KESTREL_PROFILE_DIR, by default examples/ (the fictional sample).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

OUT=build/lambda
rm -rf "$OUT"
mkdir -p "$OUT"
cp -R src/kestrel "$OUT/"
PROFILE_DIR="${KESTREL_PROFILE_DIR:-examples}"
mkdir -p "$OUT/kestrel/profile"
for f in criteria.md profile.yaml companies.yaml; do
  cp "$PROFILE_DIR/$f" "$OUT/kestrel/profile/$f"
done
find "$OUT" -name '__pycache__' -prune -exec rm -rf {} +

.venv/bin/pip install --quiet --target "$OUT" --only-binary=:all: \
  --platform manylinux2014_aarch64 --implementation cp --python-version 3.11 \
  --require-hashes -r requirements.txt

# boto3/botocore come with the Lambda runtime: shipping our own copy only adds ~70 MB.
rm -rf "$OUT"/boto3 "$OUT"/boto3-* "$OUT"/botocore "$OUT"/botocore-* "$OUT"/s3transfer "$OUT"/s3transfer-*

echo "Built $OUT ($(du -sh "$OUT" | cut -f1))"
