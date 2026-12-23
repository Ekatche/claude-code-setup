#!/usr/bin/with-contenv bash
# Run by the image at start-up, as root, once its host keys exist.
set -euo pipefail

# The login directory of the user is /config.
for folder in incoming processed failed; do
    install -d -o "$PUID" -g "$PGID" "/config/$folder"
done
for file in /seed/*.csv; do
    target="/config/incoming/$(basename "$file")"
    install -o "$PUID" -g "$PGID" -m 644 "$file" "$target"
    # A recent file is left alone, as it may still be uploading: make the sample old.
    touch -d "2000-01-01 00:00:00" "$target"
done

# Hand the public host keys to the client over a shared volume, so that it never has to
# trust what the network answers.
for key in /config/ssh_host_keys/*.pub; do
    awk '{print "[sftp]:2222 " $1 " " $2}' "$key"
done > /shared/known_hosts
chmod 644 /shared/known_hosts
