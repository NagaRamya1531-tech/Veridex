BEGIN;
-- Explicit admission is separate from existing corpus/document grants.
-- Only the deployment administrator may configure these principals.
CREATE TABLE veridex.production_principals (
    actor_id uuid PRIMARY KEY,
    enabled boolean NOT NULL DEFAULT false
);
ALTER TABLE veridex.production_principals ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON veridex.production_principals
    FROM PUBLIC, veridex_app, veridex_worker, veridex_indexer, veridex_job_ops;

-- The isolated definer can answer only whether the current trusted actor is
-- enabled; it cannot disclose or modify principal rows.
CREATE FUNCTION veridex.production_actor_enabled() RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog
AS $$
    SELECT EXISTS (
        SELECT 1 FROM veridex.production_principals
        WHERE actor_id = nullif(current_setting('veridex.actor', true), '')::uuid
          AND enabled
    )
$$;
REVOKE ALL ON FUNCTION veridex.production_actor_enabled() FROM PUBLIC;
-- Existing SECURITY DEFINER index/preview and retry functions execute
-- actor-mediated policies as these constrained NOLOGIN roles. PostgreSQL
-- can check the nested function privilege while planning even in local
-- mode. Grant only the boolean predicate, never access to the table.
GRANT EXECUTE ON FUNCTION veridex.production_actor_enabled()
    TO veridex_app, veridex_indexer, veridex_job_ops;

-- Preserve the established local development path; production's server-owned
-- transaction marker makes every existing actor-mediated RLS policy fail closed.
CREATE OR REPLACE FUNCTION veridex.actor() RETURNS uuid
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = pg_catalog
AS $$
    SELECT CASE
        WHEN current_setting('veridex.production', true) = 'on'
        THEN CASE WHEN veridex.production_actor_enabled()
                  THEN nullif(current_setting('veridex.actor', true), '')::uuid END
        ELSE nullif(current_setting('veridex.actor', true), '')::uuid
    END
$$;
COMMIT;
