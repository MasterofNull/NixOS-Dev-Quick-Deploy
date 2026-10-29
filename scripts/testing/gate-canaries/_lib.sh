#!/usr/bin/env bash
# Shared helpers for tier0.d gate canaries (sourced, not executed).
# A canary proves a gate CAN fail: it builds a throwaway fixture, requires the check to PASS on
# the clean fixture, then introduces the known-bad condition and requires a non-zero exit whose
# output contains the expected FAIL substring. Canary exit 0 == gate demonstrably fails correctly.

CANARY_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"

# Hooks export GIT_DIR/GIT_INDEX_FILE/GIT_WORK_TREE; a fixture `git init` would hit the real repo.
# Keep this list in sync with scripts/governance/lib/clean-git-env.sh.
for _v in GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES \
          GIT_COMMON_DIR GIT_PREFIX GIT_NAMESPACE GIT_CEILING_DIRECTORIES; do
  unset "$_v"
done
unset _v

canary_die() { echo "CANARY-FAIL [${CANARY_NAME:-?}]: $*" >&2; exit 1; }

FX=""
canary_fixture() { # creates $FX (mktemp) and arranges cleanup of that directory only
  FX="$(mktemp -d "${TMPDIR:-/tmp}/gate-canary.XXXXXX")"
  [[ -n "$FX" && -d "$FX" && "$FX" == */gate-canary.* ]] || canary_die "mktemp failed"
  trap 'rm -rf -- "$FX"' EXIT
}

fx_copy() { # <repo-relative path>... copy files/dirs from the real repo into the fixture
  local p
  for p in "$@"; do
    [[ -e "$CANARY_REPO/$p" ]] || canary_die "fixture source missing: $p"
    mkdir -p "$FX/$(dirname "$p")"
    cp -aL "$CANARY_REPO/$p" "$FX/$p"   # -L: agent files such as CLAUDE.md may be symlinks
  done
}

fx_git_init() { # git repo in $FX with one baseline commit of everything copied so far
  (cd "$FX" && git init -q . && git config user.email canary@example.invalid \
    && git config user.name canary && git config commit.gpgsign false \
    && git config core.hooksPath /dev/null \
    && git add -A && git commit -q -m baseline) || canary_die "fixture git init failed"
}

OUT=""; RC=0
fx_run() { # run a command inside the fixture, capturing combined output in $OUT and status in $RC
  OUT="$(cd "$FX" && "$@" 2>&1)" && RC=0 || RC=$?
}

expect_pass() { # <label> : last fx_run must have exited 0 (proves the fixture is sound)
  [[ $RC -eq 0 ]] || canary_die "$1: clean fixture should PASS but exited $RC: ${OUT:0:600}"
}

expect_fail() { # <label> <substring> : last fx_run must exit non-zero with substring in output
  [[ $RC -ne 0 ]] || canary_die "$1: gate did NOT fail on the bad condition (exit 0): ${OUT:0:600}"
  [[ "$OUT" == *"$2"* ]] || canary_die "$1: gate failed (exit $RC) but not for the expected reason '$2': ${OUT:0:600}"
}

canary_ok() { echo "CANARY-OK [${CANARY_NAME}]: gate passed clean fixture and failed on '$1' (exit $RC)"; exit 0; }
