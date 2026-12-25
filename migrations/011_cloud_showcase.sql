BEGIN;
-- External operator admission is separate from stage-specific clearances. No
-- runtime login can approve a source, a canonical artifact or an index grant.
CREATE TABLE veridex.cloud_synthetic_assets (
    asset_id uuid PRIMARY KEY REFERENCES veridex.file_assets,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    provenance text NOT NULL CHECK (length(provenance) BETWEEN 1 AND 200),
    revoked_at timestamptz
);
ALTER TABLE veridex.cloud_synthetic_assets ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON veridex.cloud_synthetic_assets FROM PUBLIC, veridex_app, veridex_worker, veridex_indexer, veridex_job_ops;
GRANT SELECT ON veridex.cloud_synthetic_assets TO veridex_job_ops;
CREATE POLICY cloud_asset_read ON veridex.cloud_synthetic_assets FOR SELECT TO veridex_job_ops USING (true);
CREATE FUNCTION veridex.cloud_revoke_asset() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    IF TG_OP='DELETE' OR NEW.asset_id<>OLD.asset_id OR NEW.sha256<>OLD.sha256
       OR OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL THEN
        RAISE EXCEPTION 'cloud approval can only be revoked' USING ERRCODE='42501';
    END IF;
    UPDATE veridex.development_clearances SET revoked_at=NEW.revoked_at
        WHERE asset_id=OLD.asset_id AND revoked_at IS NULL;
    UPDATE veridex.local_index_grants g SET revoked_at=NEW.revoked_at
        FROM veridex.embedding_sets e JOIN veridex.processing_jobs j ON j.id=e.job_id
        WHERE e.id=g.embedding_id AND j.asset_id=OLD.asset_id AND g.revoked_at IS NULL;
    RETURN NEW;
END
$$;
CREATE TRIGGER cloud_revoke_asset BEFORE UPDATE OR DELETE ON veridex.cloud_synthetic_assets
    FOR EACH ROW EXECUTE FUNCTION veridex.cloud_revoke_asset();
REVOKE ALL ON FUNCTION veridex.cloud_revoke_asset() FROM PUBLIC;
CREATE FUNCTION veridex.cloud_dispatch(job uuid,worker uuid,token uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT veridex.job_dispatch(job,worker,token) AND EXISTS (
        SELECT 1 FROM veridex.processing_jobs j
        JOIN veridex.cloud_synthetic_assets a ON a.asset_id=j.asset_id AND a.sha256=j.sha256
        WHERE j.id=job AND a.revoked_at IS NULL)
$$;
-- Only already granted, live index sources; no payload or credentials exposed.
CREATE FUNCTION veridex.cloud_index_targets()
RETURNS TABLE (embedding_id uuid, previous uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT e.id,i.embedding_id FROM veridex.embedding_sets e
    JOIN veridex.processing_jobs j ON j.id=e.job_id
    JOIN veridex.cloud_synthetic_assets a ON a.asset_id=j.asset_id AND a.sha256=j.sha256
    LEFT JOIN veridex.index_publications i ON i.document_id=j.document_id
    WHERE a.revoked_at IS NULL AND EXISTS (SELECT 1 FROM veridex.index_source(e.id))
    ORDER BY (i.embedding_id IS NOT DISTINCT FROM e.id),e.id LIMIT 101
$$;
-- Plain role grants and SET LOCAL ROLE are portable to PostgreSQL 14/15.
-- The managed replay adapter explicitly enables SET and INHERIT on PG16+.
GRANT veridex_job_ops TO CURRENT_USER;
GRANT veridex_indexer TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_job_ops;
GRANT SELECT ON veridex.index_publications TO veridex_job_ops;
CREATE POLICY cloud_index_pointer_read ON veridex.index_publications FOR SELECT TO veridex_job_ops USING (true);
ALTER FUNCTION veridex.cloud_dispatch(uuid,uuid,uuid) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.cloud_index_targets() OWNER TO veridex_job_ops;
REVOKE CREATE ON SCHEMA veridex FROM veridex_job_ops;

-- Reconcile the already-provisioned managed registry as well as fresh installs.
-- ACL changes MUST be executed as each function's owner, before relinquishing
-- temporary membership. PostgreSQL can otherwise emit warnings, not errors.
SET LOCAL ROLE veridex_job_ops;
REVOKE ALL ON FUNCTION
    veridex.maintain_jobs(),veridex.claim_job(uuid,integer),
    veridex.job_dispatch(uuid,uuid,uuid),veridex.finish_job(uuid,uuid,uuid,text,integer),
    veridex.job_metrics(),veridex.claim_extraction(uuid,integer),
    veridex.extraction_input(uuid,uuid,uuid),veridex.publish_extraction(uuid,uuid,uuid,text,text),
    veridex.canonical_claim(uuid,integer),veridex.canonical_input(uuid,uuid,uuid),
    veridex.commit_canonical(uuid,uuid,uuid,uuid,text,text),veridex.activate_canonical(uuid,uuid,uuid),
    veridex.claim_chunk(uuid,integer),veridex.chunk_input(uuid,uuid,uuid),
    veridex.commit_chunks(uuid,uuid,uuid,uuid,text,text),veridex.claim_embedding(uuid,integer),
    veridex.embedding_input(uuid,uuid,uuid),veridex.commit_embeddings(uuid,uuid,uuid,uuid,text,text,bytea),
    veridex.index_source(uuid),veridex.retry_job(uuid),veridex.cloud_dispatch(uuid,uuid,uuid),
    veridex.cloud_index_targets()
FROM PUBLIC,veridex_app,veridex_worker,veridex_indexer;
GRANT EXECUTE ON FUNCTION
    veridex.maintain_jobs(),veridex.claim_job(uuid,integer),
    veridex.job_dispatch(uuid,uuid,uuid),veridex.finish_job(uuid,uuid,uuid,text,integer),
    veridex.job_metrics(),veridex.claim_extraction(uuid,integer),
    veridex.extraction_input(uuid,uuid,uuid),veridex.publish_extraction(uuid,uuid,uuid,text,text),
    veridex.canonical_claim(uuid,integer),veridex.canonical_input(uuid,uuid,uuid),
    veridex.commit_canonical(uuid,uuid,uuid,uuid,text,text),veridex.activate_canonical(uuid,uuid,uuid),
    veridex.claim_chunk(uuid,integer),veridex.chunk_input(uuid,uuid,uuid),
    veridex.commit_chunks(uuid,uuid,uuid,uuid,text,text),veridex.claim_embedding(uuid,integer),
    veridex.embedding_input(uuid,uuid,uuid),veridex.commit_embeddings(uuid,uuid,uuid,uuid,text,text,bytea),
    veridex.cloud_dispatch(uuid,uuid,uuid)
TO veridex_worker;
GRANT EXECUTE ON FUNCTION veridex.index_source(uuid),veridex.cloud_index_targets() TO veridex_indexer;
GRANT EXECUTE ON FUNCTION veridex.retry_job(uuid) TO veridex_app;
RESET ROLE;
SET LOCAL ROLE veridex_indexer;
REVOKE ALL ON FUNCTION veridex.index_live(uuid,uuid),veridex.context_source(uuid,uuid)
FROM PUBLIC,veridex_app,veridex_worker;
GRANT EXECUTE ON FUNCTION veridex.index_live(uuid,uuid),veridex.context_source(uuid,uuid) TO veridex_app;
RESET ROLE;
REVOKE veridex_job_ops FROM CURRENT_USER;
REVOKE veridex_indexer FROM CURRENT_USER;
COMMIT;
