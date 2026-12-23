#!/usr/bin/env bash
# Clone routsom/portcullis at the pinned commit into vendor/ (git-ignored) and
# build it. Needs a Rust toolchain (rustup). Only the optional policy gate uses
# it (`make gate-demo`, `GATE=1 make eval-ontology`). Apache 2.0.
set -euo pipefail

REPO="https://github.com/routsom/portcullis.git"
# The repo has no release tags; this is the merge of PR #1 (brokered upstreams).
COMMIT="052e8b85f34a51cf987cf69b75287cdb5bd54671"
DEST="$(cd "$(dirname "$0")/.." && pwd)/vendor/portcullis"

if [ ! -d "$DEST/.git" ]; then
  mkdir -p "$DEST"
  git -C "$DEST" init --quiet
  git -C "$DEST" fetch --quiet --depth 1 "$REPO" "$COMMIT"
  git -c advice.detachedHead=false -C "$DEST" checkout --quiet FETCH_HEAD
fi

actual="$(git -C "$DEST" rev-parse HEAD)"
if [ "$actual" != "$COMMIT" ]; then
  echo "vendor/portcullis is at $actual, expected $COMMIT." >&2
  echo "Delete vendor/portcullis and run this script again." >&2
  exit 1
fi
cargo build --quiet --release --locked --manifest-path "$DEST/Cargo.toml" -p pc-cli
echo "vendor/portcullis at $COMMIT, built"
