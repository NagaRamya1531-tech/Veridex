#!/bin/sh
set -eu
# Disposable non-superuser registry: never connect to a real database.
name="veridex-cloud-migration-$$"
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM
docker run -d --name "$name" -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17-bookworm >/dev/null
i=0
until docker exec "$name" sh -c 'test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres' >/dev/null 2>&1; do
    i=$((i+1)); test "$i" -lt 60; sleep 1
done
docker exec "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -c 'CREATE ROLE cloud_migrator LOGIN CREATEROLE NOSUPERUSER NOBYPASSRLS' -c 'CREATE DATABASE cloud_test OWNER cloud_migrator'
uv run --locked python scripts/cloud_migrations.py | docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U cloud_migrator -d cloud_test
result=$(docker exec "$name" psql -X -A -t -v ON_ERROR_STOP=1 -U cloud_migrator -d cloud_test -c "SELECT NOT pg_has_role(current_user,'veridex_job_ops','USAGE') AND NOT pg_has_role(current_user,'veridex_indexer','USAGE') AND NOT has_table_privilege('veridex_app','veridex.production_principals','SELECT') AND NOT has_function_privilege('veridex_worker','veridex.production_actor_enabled()','EXECUTE') AND NOT has_table_privilege('veridex_worker','veridex.cloud_synthetic_assets','SELECT') AND NOT has_function_privilege('veridex_app','veridex.cloud_index_targets()','EXECUTE') AND has_function_privilege('veridex_indexer','veridex.cloud_index_targets()','EXECUTE')")
test "$result" = t
echo "M21 managed migration smoke passed"
