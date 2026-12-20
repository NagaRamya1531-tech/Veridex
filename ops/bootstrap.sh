#!/bin/sh
# Sourced by the official image only when initializing an empty volume.
for migration in /migrations/*.sql; do
    psql -X -v ON_ERROR_STOP=1 -U postgres -d postgres -f "$migration"
done
psql -X -v ON_ERROR_STOP=1 -U postgres -d postgres <<'SQL'
CREATE ROLE local_api LOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS;
GRANT veridex_app TO local_api;
SQL
echo 'localmap nobody local_api' >> "$PGDATA/pg_ident.conf"
printf '%s\n' 'local all postgres peer' 'local postgres local_api peer map=localmap' > "$PGDATA/pg_hba.conf"
