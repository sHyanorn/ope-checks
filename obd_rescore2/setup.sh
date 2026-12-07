#!/usr/bin/env bash
# The code of C3 and C4 at its registered commits and the environments of Section 5.
#
#     obd_rescore2/setup.sh DIR [ENV ...]     ENV: study, l6, chips (default: all three)
#
# Writes DIR/src/<repository> and DIR/envs/<env>. The study environment is the one of
# obd_rescore. l6 and chips are installed from locks/<env>.txt with their hashes, compiled as
# the first lines of locks/<env>.in say.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
dir=$(realpath -m "$1")
shift
envs=("$@")
[ ${#envs[@]} -gt 0 ] || envs=(study l6 chips)
mkdir -p "$dir/src" "$dir/envs"

fetch() { # repository, commit
  local path="$dir/src/${1#*/}"
  [ -d "$path" ] || git clone -q "https://github.com/$1.git" "$path"
  git -C "$path" checkout -q "$2"
  if [ "$(git -C "$path" rev-parse HEAD)" != "$2" ]; then
    echo "$path is not at $2" >&2
    exit 1
  fi
}

fetch amazon-science/ope-learn-action-embeddings 87296599f79071637003fea99c538e463718a19f
fetch amazon-science/ope-cluster-context 2e533e9ba15546dd48e43df6dbd230812b903504

declare -A python=([l6]=3.8.20 [chips]=3.9.25)
for env in "${envs[@]}"; do
  if [ "$env" = study ]; then
    "$here/../obd_rescore/setup.sh" "$dir" study
    continue
  fi
  uv python install -q "${python[$env]}"
  [ -x "$dir/envs/$env/bin/python" ] || uv venv -q -p "${python[$env]}" "$dir/envs/$env"
  uv pip sync -q -p "$dir/envs/$env/bin/python" --require-hashes "$here/locks/$env.txt"
done
