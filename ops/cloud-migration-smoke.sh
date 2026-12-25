#!/bin/sh
set -eu
# Disposable databases only; no exposed port or real database credentials.
name="veridex-cloud-migration-$$"
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM
start() {
    docker run -d --name "$name" -e POSTGRES_HOST_AUTH_METHOD=trust "$1" >/dev/null
    i=0
    until docker exec "$name" sh -c 'test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres' >/dev/null 2>&1; do
        i=$((i+1)); test "$i" -lt 60; sleep 1
    done
}
check_acl() {
    invalid=$(docker exec -i "$name" psql -X -A -t -v ON_ERROR_STOP=1 -U "$1" -d "$2" < ops/cloud-acl-check.sql)
    if [ -n "$invalid" ]; then
        printf 'Incorrect function ACL or role boundary:\n%s\n' "$invalid" >&2
        exit 1
    fi
    result=$(docker exec "$name" psql -X -A -t -v ON_ERROR_STOP=1 -U "$1" -d "$2" -c "SELECT NOT has_table_privilege('veridex_app','veridex.production_principals','SELECT') AND NOT has_function_privilege('veridex_worker','veridex.production_actor_enabled()','EXECUTE') AND NOT has_table_privilege('veridex_worker','veridex.cloud_synthetic_assets','SELECT')")
    test "$result" = t
}
# Reproduce the pre-PG16 syntax used by the owner's older local development DB.
start postgres:14-bookworm
cat migrations/*.sql | docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d postgres
check_acl postgres postgres
echo "M21 legacy local migration and ACL contract passed"
cleanup
# Managed production-like PG17, non-superuser administrator.
start postgres:17-bookworm
docker exec "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -c 'CREATE ROLE cloud_migrator LOGIN CREATEROLE NOSUPERUSER NOBYPASSRLS' -c 'CREATE DATABASE cloud_test OWNER cloud_migrator'
uv run --locked python scripts/cloud_migrations.py | docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U cloud_migrator -d cloud_test
check_acl cloud_migrator cloud_test
echo "M21 managed migration smoke passed"
