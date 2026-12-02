#!/bin/sh
# One-off: hand the data folders of the images we do not build to the unprivileged user they now run as.
#
# MinIO, Caddy and the nightly backup run as DATA_UID:DATA_GID (default 10001:10001, docker-compose.yml). Folders made
# when they ran as root belong to root, so they could no longer write to them. Run this ONCE per install, as root, with
# the stack stopped, and only when you choose to: nothing in the stack ever calls it.
#
#   docker compose --profile https down
#   sudo ops/migrate-data-ownership.sh --dry-run     # what it would do
#   sudo ops/migrate-data-ownership.sh               # do it
#
# Options:  --env-file FILE   read the settings from FILE (default: .env in the repository)
#           --dry-run         print what would change and change nothing (needs no root)
# Settings (the environment first, then the env file, as docker compose reads them), with the compose defaults:
#   KARAOKE_DATA_DIR (./data)  MINIO_DATA_DIR ($KARAOKE_DATA_DIR/minio)  CADDY_DATA_DIR ($KARAOKE_DATA_DIR/caddy)
#   BACKUP_DATA_DIR ($KARAOKE_DATA_DIR/backups)  DATA_UID (10001)  DATA_GID (10001)
# Postgres's folder and your music folder are left alone: Postgres sets up its own, and the music is read-only.
set -eu

cd "$(dirname "$0")/.."
env_file=.env
dry_run=''
while [ $# -gt 0 ]; do
    case $1 in
        --env-file) env_file=${2:?--env-file needs a file}; shift 2 ;;
        --dry-run) dry_run=1; shift ;;
        *) echo "usage: $0 [--env-file FILE] [--dry-run]" >&2; exit 2 ;;
    esac
done

# setting NAME DEFAULT: NAME from the environment or the last NAME= line of the env file (blank counts as unset)
setting() {
    value=$(printenv "$1" || true)
    if [ -z "$value" ] && [ -f "$env_file" ]; then
        value=$(sed -n "s/^$1=//p" "$env_file" | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/")
    fi
    echo "${value:-$2}"
}

data_dir=$(setting KARAOKE_DATA_DIR ./data)
uid=$(setting DATA_UID 10001)
gid=$(setting DATA_GID 10001)
minio_dir=$(setting MINIO_DATA_DIR "$data_dir/minio")
caddy_dir=$(setting CADDY_DATA_DIR "$data_dir/caddy")
backup_dir=$(setting BACKUP_DATA_DIR "$data_dir/backups")

if [ -z "$dry_run" ] && [ "$(id -u)" -ne 0 ]; then
    echo "migrate-data-ownership: this changes who owns the data folders, so it must run as root: sudo $0" >&2
    exit 1
fi

for dir in "$minio_dir" "$caddy_dir" "$backup_dir"; do
    if [ -n "$dry_run" ]; then
        echo "would chown -R -h $uid:$gid $dir"
        continue
    fi
    # A missing folder is made here: left to Docker it would be created as root, and the container could not write to it
    mkdir -p "$dir"
    echo "chown -R -h $uid:$gid $dir"
    chown -R -h "$uid:$gid" "$dir"
done
