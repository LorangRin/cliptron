#!/bin/sh
set -eu

# Numbers only: these end up in chown and su-exec.
PUID=${PUID:-1000}
PGID=${PGID:-1000}
case "$PUID$PGID" in
  *[!0-9]*) echo "PUID and PGID must be numbers" >&2; exit 1 ;;
esac

if [ "$(id -u)" = 0 ] && { [ "$PUID" -eq 0 ] || [ "$PGID" -eq 0 ]; }; then
  echo "PUID and PGID cannot be 0: Cliptron does not run as root" >&2
  exit 1
fi

case "$(echo "${AUTO_UPDATE_YTDLP:-true}" | tr '[:upper:]' '[:lower:]')" in
  true | 1 | yes | on)
    if [ "$(id -u)" = 0 ]; then
      echo "Checking for a yt-dlp update..."
      # Only prebuilt wheels, so no package code runs as root.
      timeout 120 /opt/venv/bin/pip install --quiet --no-cache-dir --only-binary :all: \
        --disable-pip-version-check --root-user-action=ignore --upgrade "yt-dlp[default]" \
        || echo "yt-dlp update failed. Starting with the installed version." >&2
    else
      echo "yt-dlp is not updated because the container was started with a custom user." >&2
    fi
    ;;
esac

if [ "$(id -u)" != 0 ]; then
  exec tini -- "$@"
fi

for dir in /data /downloads; do
  # Changes only what is wrong, so a large download folder does not slow down the start.
  find "$dir" \( ! -user "$PUID" -o ! -group "$PGID" \) -exec chown -h "$PUID:$PGID" {} + \
    || echo "Could not change the owner of everything in $dir" >&2
done
if ! su-exec "$PUID:$PGID" test -w /downloads; then
  echo "User $PUID:$PGID cannot write to the download folder" >&2
  exit 1
fi

# tini must run as the same user as the app, or it is not allowed to pass on the stop signal.
exec su-exec "$PUID:$PGID" tini -- "$@"
