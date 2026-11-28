#!/usr/bin/env bash
# Zen Link Size – install, update and uninstall as a local Zen mod.
#
#   ./install.sh                installs the mod into your Zen profile
#                               (run it again to update)
#   ./install.sh --uninstall    removes the mod and its settings
#
# Options:
#   --profile DIR    Zen profile directory   (default: this install's profile, from installs.ini)
#   --dry-run        only prints what it would do
#
# Zen must not have the profile open (Cmd+Q). Needs python3.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ZEN_SUPPORT="$HOME/Library/Application Support/zen"

PROFILE=""
MODE="install"
DRY_RUN=()

die() {
  echo "Error: $*" >&2
  exit 1
}

usage() {
  sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  exit "${1:-0}"
}

while (($#)); do
  case "$1" in
    --profile) PROFILE="${2:?--profile needs a path}"; shift 2 ;;
    --uninstall) MODE="uninstall"; shift ;;
    --dry-run) DRY_RUN=(--dry-run); shift ;;
    -h|--help) usage 0 ;;
    *) echo "Unknown option: $1" >&2; usage 1 ;;
  esac
done

# Profile this Zen install starts with (installs.ini), else Default=1 from profiles.ini.
default_profile() {
  local rel=""
  if [[ -f "$ZEN_SUPPORT/installs.ini" ]]; then
    rel="$(awk -F= '/^Default=/ { sub(/^Default=/, ""); print; exit }' "$ZEN_SUPPORT/installs.ini")"
  fi
  if [[ -z "$rel" && -f "$ZEN_SUPPORT/profiles.ini" ]]; then
    rel="$(awk -F= '/^\[/ { path = "" } /^Path=/ { sub(/^Path=/, ""); path = $0 } /^Default=1/ { print path; exit }' \
      "$ZEN_SUPPORT/profiles.ini")"
  fi
  [[ -n "$rel" ]] || return 1
  case "$rel" in
    /*) echo "$rel" ;;
    *) echo "$ZEN_SUPPORT/$rel" ;;
  esac
}

command -v python3 >/dev/null 2>&1 || die "python3 not found (on macOS: xcode-select --install)"

# Everything goes into your profile, which needs no sudo. Files written as
# root would be unreadable for Zen, which runs as you.
((EUID != 0)) || die "do not run the installer with sudo; it only writes to your Zen profile."

if [[ -z "$PROFILE" ]]; then
  PROFILE="$(default_profile)" || die "could not find a Zen profile (pass --profile DIR)"
fi
[[ -f "$PROFILE/prefs.js" ]] || die "$PROFILE does not look like a Zen profile (no prefs.js)"

# A running Zen holds its profile's .parentlock open. Other Zen windows on
# other profiles do not matter.
if command -v lsof >/dev/null 2>&1 && lsof -t -- "$PROFILE/.parentlock" >/dev/null 2>&1; then
  if ((${#DRY_RUN[@]})); then
    echo "Note: Zen has this profile open – quit it (Cmd+Q) before a real run."
  else
    die "Zen has this profile open. Quit it (Cmd+Q) and run the script again."
  fi
fi

echo "Profile: $PROFILE"
echo

python3 -I "$HERE/tools/zen_mods.py" "$MODE" "$PROFILE" ${DRY_RUN[@]+"${DRY_RUN[@]}"}

echo
if ((${#DRY_RUN[@]})); then
  echo "Dry run: nothing was changed."
elif [[ "$MODE" == "install" ]]; then
  echo "Done. Start Zen and set the sizes in Settings → Zen Mods → Zen Link Size."
else
  echo "Uninstalled."
fi
