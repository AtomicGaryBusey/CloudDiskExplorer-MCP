#!/usr/bin/env bash
# Backlog item 61 (a): a checkout of cdexp at a pushed commit, for running this project's tests against it instead of
# cdexp's live working tree (another session edits that tree, and a half-made edit there once failed a run).
#
#   tests/pin-cdexp.sh COMMIT DIR      # makes DIR/src (a git worktree of cdexp at COMMIT) and DIR/venv
#   eval "$(tests/pin-cdexp.sh --env DIR)"   # then run pytest as usual
#   git -C ~/AzureVhdExplorer worktree remove DIR/src    # when done (then rm -rf DIR)
#
# `git worktree add` writes only into cdexp's .git (its worktree list); nothing in cdexp's tree is touched. DIR/venv is
# a venv of the live venv's base Python whose one .pth puts DIR/src first and then the live venv's site-packages, so
# the pin runs with the live venv's dependencies (cdexp's optional readers included) and imports cdexp from DIR/src,
# even under -I (cdexp starts `python -I -m cdexp.mailstore`, and a .pth is read there; PYTHONPATH is not). The live
# venv's own .pth files are not read, so its editable install of the live tree does not come in. A pin whose commit
# needs a dependency the live venv lacks needs a full install instead (as the eval pins have: pip install
# 'DIR/src[extras]' into a venv of its own); conftest refuses a pin whose Python imports cdexp from anywhere else.
set -euo pipefail

CDEXP_REPO=${CDEXP_REPO:-$HOME/AzureVhdExplorer}
LIVE_VENV=${CDEXP_LIVE_VENV:-$CDEXP_REPO/.venv}

if [[ ${1:-} == --env ]]; then
    dir=$(cd "$2" && pwd)
    printf 'export CDEXP_TEST_CDEXP_SRC=%q CDEXP_MCP_CDEXP=%q\n' "$dir/src" "$dir/venv/bin/cdexp"
    exit 0
fi
if [[ $# -ne 2 ]]; then
    echo "usage: $0 COMMIT DIR | $0 --env DIR" >&2
    exit 2
fi
commit=$1
mkdir -p "$2"
dir=$(cd "$2" && pwd)
[[ -e $dir/src || -e $dir/venv ]] && { echo "$dir already holds src or venv" >&2; exit 1; }

git -C "$CDEXP_REPO" worktree add --detach "$dir/src" "$commit" >&2
base=$(sed -n 's/^home = //p' "$LIVE_VENV/pyvenv.cfg")
version=$("$LIVE_VENV/bin/python" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')
"$base/python$version" -m venv "$dir/venv"
site=$("$dir/venv/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
live_site=$("$LIVE_VENV/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
printf '%s\n%s\n' "$dir/src" "$live_site" > "$site/00-cdexp-pin.pth"
cat > "$dir/venv/bin/cdexp" <<EOF
#!$dir/venv/bin/python
import sys
from cdexp.cli import main
if __name__ == "__main__":
    sys.exit(main())
EOF
chmod +x "$dir/venv/bin/cdexp"
found=$("$dir/venv/bin/python" -I -c 'import cdexp, os; print(os.path.dirname(os.path.dirname(cdexp.__file__)))')
[[ $(cd "$found" && pwd -P) == $(cd "$dir/src" && pwd -P) ]] || { echo "the pin imports cdexp from $found" >&2; exit 1; }
echo "cdexp $(git -C "$dir/src" rev-parse --short HEAD) pinned in $dir" >&2
"$0" --env "$dir"
