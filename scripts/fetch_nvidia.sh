#!/usr/bin/env bash
# Clone NVIDIA Auto Ontology at the pinned release into vendor/ (git-ignored).
# Nothing from it is committed to this repo. Apache 2.0, see README.
set -euo pipefail

REPO="https://github.com/NVIDIA/auto-ontology.git"
TAG="v1.3.0"
COMMIT="25318762ed36b717b4d87a6826e09ea42fccef3f"
DEST="$(cd "$(dirname "$0")/.." && pwd)/vendor/auto-ontology"

if [ ! -d "$DEST/.git" ]; then
  mkdir -p "$(dirname "$DEST")"
  git -c advice.detachedHead=false clone --quiet --depth 1 --branch "$TAG" "$REPO" "$DEST"
fi

actual="$(git -C "$DEST" rev-parse HEAD)"
if [ "$actual" != "$COMMIT" ]; then
  echo "vendor/auto-ontology is at $actual, expected $COMMIT ($TAG)." >&2
  echo "Delete vendor/auto-ontology and run this script again." >&2
  exit 1
fi
echo "vendor/auto-ontology at $TAG ($COMMIT)"
