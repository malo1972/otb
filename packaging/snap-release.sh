#!/usr/bin/env bash
# Build the OTB snap, try it locally and release it to the Snap Store.
#
# Run in a normal terminal, not inside VS Code: VS Code is itself a snap and
# cannot start snapcraft or LXD.
#
#   packaging/snap-release.sh               build, install, test, upload to stable
#   packaging/snap-release.sh -c candidate  release to another channel
#   packaging/snap-release.sh --no-build    reuse the .snap that is already there
#   packaging/snap-release.sh --no-upload   only build and install locally
#
# The version comes from APP_VERSION in otb.py; the snap takes it from the
# newest <release> in the AppStream metainfo, so both must agree.
set -euo pipefail

NAME=opening-tree-builder
CHANNEL=stable
BUILD=1
UPLOAD=1

while [ $# -gt 0 ]; do
  case "$1" in
    -c|--channel) CHANNEL="$2"; shift 2 ;;
    --no-build) BUILD=0; shift ;;
    --no-upload) UPLOAD=0; shift ;;
    -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/.."

ask() {  # ask "question": yes -> 0, no -> 1
  local answer
  read -r -p "$1 [y/N] " answer
  [[ "$answer" =~ ^[YyJj] ]]
}

step() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }

VERSION=$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' otb.py)
METAINFO=packaging/linux/ch.gambitgear.OTB.metainfo.xml
NEWEST=$(grep -o '<release version="[^"]*"' "$METAINFO" | head -1 | cut -d'"' -f2)
ARCH=$(dpkg --print-architecture 2>/dev/null || echo amd64)
SNAP_FILE="${NAME}_${VERSION}_${ARCH}.snap"

echo "Version:  $VERSION (otb.py), newest metainfo release: $NEWEST"
echo "Snap:     $SNAP_FILE"
echo "Channel:  $CHANNEL"
if [ "$VERSION" != "$NEWEST" ]; then
  echo "The metainfo's newest <release> ($NEWEST) is not $VERSION: the snap would get the wrong version." >&2
  echo "Add a <release version=\"$VERSION\"> to $METAINFO first." >&2
  exit 1
fi
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Note: there are uncommitted changes; they go into the snap."
  ask "Go on anyway?" || exit 1
fi

if [ "$BUILD" = 1 ]; then
  if [ ! -f google_secrets.json ]; then
    echo "google_secrets.json is missing: Sync Books could not sign in (see core/otb_sync.py)." >&2
    exit 1
  fi
  step "Building the snap (snapcraft pack)"
  rm -f "$SNAP_FILE"
  snapcraft pack
fi
[ -f "$SNAP_FILE" ] || { echo "$SNAP_FILE not found." >&2; exit 1; }

step "Installing it locally"
sudo snap install --dangerous "./$SNAP_FILE"

step "Starting it: check that it works, then close the window"
"$NAME" || true

if [ "$UPLOAD" = 0 ]; then
  echo "Not uploaded (--no-upload)."
  exit 0
fi
ask "Did it work? Upload $VERSION to the '$CHANNEL' channel?" || { echo "Not uploaded."; exit 0; }

step "Logging in to the Snap Store (if needed)"
snapcraft whoami >/dev/null 2>&1 || snapcraft login

step "Uploading and releasing to $CHANNEL"
snapcraft upload --release="$CHANNEL" "$SNAP_FILE"

step "Switching the local install back to the store version"
sudo snap refresh "$NAME" --amend --channel="$CHANNEL"

step "Store status"
snap info "$NAME" | sed -n '/^channels:/,$p'
