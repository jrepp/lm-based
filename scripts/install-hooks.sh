#!/usr/bin/env bash
# Install the native push guard; pre-commit only exposes one ref from a multi-ref push.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
# Resolve the hook inside this repository's git directory. Do not use
# `git rev-parse --git-path hooks/...` here: it follows core.hooksPath, so on a
# host that disables hooks globally (core.hooksPath=/dev/null) the guard would
# be written outside the repo — or the install would fail outright.
common_dir="$(git rev-parse --git-common-dir)"
hook="$common_dir/hooks/pre-push"
wrapper='#!/usr/bin/env bash
exec "$(git rev-parse --show-toplevel)/scripts/check-branch-not-merged.sh" "$@"'
if [ -e "$hook" ] && [ "$(cat "$hook")" != "$wrapper" ]; then
  echo "error: $hook already exists; preserve or remove it explicitly before installing." >&2
  exit 1
fi
# The pre-commit hook is a convenience; never let a missing or failing
# pre-commit block the push guard itself.
if command -v pre-commit >/dev/null 2>&1; then
  pre-commit install --hook-type pre-commit \
    || echo "warning: 'pre-commit install' failed; installed the pre-push guard only." >&2
else
  echo "warning: pre-commit not found on PATH; installed the pre-push guard only." >&2
fi
mkdir -p "$(dirname "$hook")"
printf '%s\n' "$wrapper" > "$hook"
chmod +x "$hook"
# Say so up front when git will not actually run the hook we just installed.
hooks_path="$(git config --get core.hooksPath || true)"
if [ -n "$hooks_path" ]; then
  echo "warning: core.hooksPath is set to '$hooks_path', so git will not run $hook." >&2
  echo "warning: unset it for this repo (git config --unset core.hooksPath) or point it at the hooks directory." >&2
fi
