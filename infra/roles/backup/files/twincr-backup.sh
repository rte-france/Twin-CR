#!/bin/bash
#
# Copyright (c) 2026, RTE (https://www.rte-france.com)
# See AUTHORS.md
# SPDX-License-Identifier: MPL-2.0
#
# Daily backup of what the playbook cannot rebuild: the Postgres databases (users, sessions), the Vault snapshot,
# the HashiCorp configs and tokens, the Nomad server state and the session manager database. Garage objects are not
# included (large). The archives contain secrets: copy them off the server.

set -euo pipefail
umask 077

DEST=/opt/twincr/backups
STAMP=$(date +%Y%m%d-%H%M%S)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$DEST"

# Postgres: every database and role, through the local socket of the container (no password needed)
PG=$(docker ps -qf name=^postgres- | head -n1)
docker exec -u postgres "$PG" sh -c 'pg_dumpall -U "$POSTGRES_USER"' > "$WORK/postgres.sql"

# Vault: raft snapshot, with the root token of the credentials file
set -a
. /etc/vault.d/vault.creds
set +a
VAULT_ADDR=http://127.0.0.1:8200 vault operator raft snapshot save "$WORK/vault.snap"

tar -czf "$DEST/twincr-$STAMP.tar.gz" \
    -C / etc/vault.d etc/nomad.d etc/consul.d opt/nomad/server opt/twincr/session-manager/data \
    -C "$WORK" postgres.sql vault.snap

# Keep the 14 most recent archives
ls -1t "$DEST"/twincr-*.tar.gz | tail -n +15 | xargs -r rm -f
