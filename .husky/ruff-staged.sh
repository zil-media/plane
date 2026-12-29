#!/usr/bin/env sh
# Python half of the pre-commit gate: the same `ruff check` Preview CI runs (backend-lint), on the
# staged files. Without it a lint break in a file the bug lane can't touch (the guard's denylist)
# lands on preview, and the fixer can only escalate it to a person.
# Same ruff version as preview-ci.yml / apps/api/pyproject.toml.
if command -v ruff >/dev/null 2>&1 && ruff --version | grep -q "0.9.7"; then
  exec ruff check --fix "$@"
elif command -v uvx >/dev/null 2>&1; then
  exec uvx ruff@0.9.7 check --fix "$@"
fi
echo "pre-commit: ruff 0.9.7 not found. Install uv (brew install uv) or: pip install ruff==0.9.7" >&2
exit 1
