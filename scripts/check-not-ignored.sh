#!/usr/bin/env bash
# Fails if any source file is excluded by .gitignore.
#
# .gitignore carries deliberately blunt patterns for sensitive files (*secret*, *password*,
# .env*) and they match on name alone, anywhere in the tree, directories included. Git does
# not complain: the file is silently left out and the commit still succeeds.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

offenders=$(
  {
    dirs=()
    for d in src tests infra scripts examples docs .github; do [ -d "$d" ] && dirs+=("$d"); done
    find "${dirs[@]}" \
      \( -name '*.py' -o -name '*.tf' -o -name '*.sh' -o -name '*.md' \
         -o -name '*.yaml' -o -name '*.yml' -o -name '*.toml' -o -name '*.json' \
         -o -name 'Dockerfile' \) \
      -not -path '*/.terraform/*' -not -path '*/__pycache__/*' 2>/dev/null
    ls README.md CHANGELOG.md LICENSE .env.example .gitignore 2>/dev/null || true  # some may not exist yet
  } \
  | sort \
  | while IFS= read -r file; do
      if git check-ignore -q "$file" 2>/dev/null; then
        printf '  %s   matched by: %s\n' "$file" "$(git check-ignore -v "$file" | cut -f1)"
      fi
    done
)

if [ -n "$offenders" ]; then
  echo "These source files are excluded by .gitignore and would never reach the repository:" >&2
  echo >&2
  echo "$offenders" >&2
  echo >&2
  echo "Rename them. Do not add a .gitignore exception: the sensitive-file patterns stay blunt" >&2
  echo "on purpose, and an exception is how one of them quietly stops protecting something." >&2
  echo >&2
  echo 'Avoid "secret", "password" and "key" in any file OR DIRECTORY name.' >&2
  exit 1
fi

# The opposite mistake, the one CI can see: a file .gitignore excludes, forced in with git add -f.
forced=$(git ls-files -ci --exclude-standard)
if [ -n "$forced" ]; then
  printf 'Tracked although .gitignore excludes them:\n%s\n' "$forced" >&2
  exit 1
fi

echo "No source file is gitignored."
