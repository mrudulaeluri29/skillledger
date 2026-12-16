#!/bin/sh
set -eu

if [ -z "${SECRET_KEY:-}" ]; then
    # Local convenience only: a random key per container start (sessions do not
    # survive a restart). Set SECRET_KEY explicitly for anything shared.
    SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
    export SECRET_KEY
    echo "WARNING: SECRET_KEY not set; generated a random one for this container." >&2
fi

exec "$@"
