#!/bin/sh
set -eu
# Railway mounts volumes as root. Only the mount directory is adjusted; no
# recursive ownership change, no symlink following, and both app and worker
# run as an unprivileged uid with no ambient privileges.
if [ "${RAILWAY_VOLUME_MOUNT_PATH:-}" != /data ] || [ -L /data ] || ! mountpoint -q /data; then
    echo cloud_persistent_volume_required >&2
    exit 78
fi
chown 65534:65534 /data
chmod 700 /data
# The CA is copied from the verified Supabase project dashboard. It is public
# certificate material, not a database password. Never print the value.
if [ -n "${VERIDEX_SUPABASE_CA:-}" ]; then
    install -d -m 0755 /run/veridex
    printf '%s\n' "$VERIDEX_SUPABASE_CA" > /run/veridex/supabase-ca.crt
    chmod 0444 /run/veridex/supabase-ca.crt
    unset VERIDEX_SUPABASE_CA
fi
export HOME=/tmp
exec setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs python -m veridex.cloud
