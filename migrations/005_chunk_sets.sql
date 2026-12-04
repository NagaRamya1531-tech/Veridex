BEGIN;
ALTER TABLE veridex.processing_jobs DROP CONSTRAINT processing_jobs_stage_check;
ALTER TABLE veridex.processing_jobs DROP CONSTRAINT processing_jobs_asset_id_stage_pipeline_revision_key;
CREATE UNIQUE INDEX processing_legacy_stage_unique
    ON veridex.processing_jobs(asset_id,stage,pipeline_revision) WHERE stage<>'chunk_document';
ALTER TABLE veridex.processing_jobs ADD CHECK (
    stage IN ('verify_registration','extract_document','normalize_document','publish_document','chunk_document')
);
ALTER TABLE veridex.development_clearances DROP CONSTRAINT development_clearances_check;
ALTER TABLE veridex.development_clearances ADD CHECK (
    (stage='verify_registration' AND execution_scope='local_metadata' AND configuration_revision IS NULL)
    OR (stage='extract_document' AND execution_scope='local_extraction' AND configuration_revision IS NOT NULL)
    OR (stage IN ('normalize_document','publish_document') AND execution_scope='local_normalization'
        AND configuration_revision IS NOT DISTINCT FROM 'm5-v1')
    OR (stage='chunk_document' AND execution_scope='local_chunking'
        AND configuration_revision IS NOT DISTINCT FROM 'm6-v1')
);
CREATE TABLE veridex.chunk_requests (
    job_id uuid PRIMARY KEY REFERENCES veridex.processing_jobs,
    publication_id uuid NOT NULL REFERENCES veridex.canonical_publications,
    artifact_sha256 text NOT NULL CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    configuration text NOT NULL CHECK (octet_length(configuration)<=4096),
    configuration_sha256 text NOT NULL CHECK (
        configuration_sha256=encode(sha256(convert_to(configuration,'UTF8')),'hex')
    ),
    UNIQUE (publication_id,configuration_sha256)
);
CREATE TABLE veridex.chunk_sets (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL UNIQUE REFERENCES veridex.chunk_requests,
    publication_id uuid NOT NULL REFERENCES veridex.canonical_publications,
    configuration_sha256 text NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    payload text NOT NULL CHECK (octet_length(payload)<=67108864),
    UNIQUE (publication_id,configuration_sha256)
);
ALTER TABLE veridex.chunk_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.chunk_sets ENABLE ROW LEVEL SECURITY;
CREATE POLICY read_chunk_requests ON veridex.chunk_requests FOR SELECT TO veridex_job_ops USING (true);
CREATE POLICY operate_chunk_sets ON veridex.chunk_sets TO veridex_job_ops USING (true);
GRANT SELECT ON veridex.chunk_requests TO veridex_job_ops;
GRANT SELECT,INSERT ON veridex.chunk_sets TO veridex_job_ops;

CREATE FUNCTION veridex.chunk_source(j veridex.processing_jobs)
RETURNS TABLE (
    publication_id uuid, artifact_id uuid, artifact_sha256 text, previous_publication uuid,
    approval_id uuid, configuration text, configuration_sha256 text, payload text
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT p.id,a.id,a.sha256,p.previous_publication,p.approval_id,
           r.configuration,r.configuration_sha256,a.payload
    FROM veridex.chunk_requests r
    JOIN veridex.canonical_publications p ON p.id=r.publication_id
    JOIN veridex.current_canonical_publications current ON current.publication_id=p.id
    JOIN veridex.canonical_artifacts a ON a.id=p.artifact_id
    JOIN veridex.canonical_approvals approval ON approval.id=p.approval_id
    JOIN veridex.extraction_artifacts e ON e.id=a.extraction_id
    JOIN veridex.processing_jobs x ON x.id=e.job_id
    WHERE j.stage='chunk_document' AND r.job_id=j.id
      AND p.document_id=j.document_id AND a.document_id=j.document_id AND a.version_id=j.version_id
      AND e.asset_id=j.asset_id AND e.source_sha256=j.sha256 AND x.status='succeeded'
      AND a.sha256=r.artifact_sha256 AND a.sha256=approval.artifact_sha256
      AND approval.artifact_id=a.id AND approval.revoked_at IS NULL
      AND veridex.canonical_approver(j.document_id,approval.actor_id)
      AND r.configuration::jsonb->>'revision'='m6-v1'
$$;
REVOKE ALL ON FUNCTION veridex.chunk_source(veridex.processing_jobs) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.chunk_source(veridex.processing_jobs) TO veridex_job_ops;

CREATE FUNCTION veridex.claim_chunk(worker uuid, lease_seconds integer)
RETURNS TABLE (job_id uuid, token uuid, attempt integer, trace uuid)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    WITH candidate AS (
        SELECT j.id FROM veridex.processing_jobs j WHERE j.stage='chunk_document'
          AND j.status='queued' AND j.available_at<=statement_timestamp()
          AND j.attempt_count<j.max_attempts AND veridex.job_eligible(j)
          AND worker IS NOT NULL AND lease_seconds BETWEEN 1 AND 300
        ORDER BY j.available_at,j.id FOR UPDATE SKIP LOCKED LIMIT 1
    )
    UPDATE veridex.processing_jobs j SET status='running',worker_id=worker,
        claim_token=gen_random_uuid(),lease_expires_at=clock_timestamp()+make_interval(secs=>lease_seconds),
        attempt_count=attempt_count+1,updated_at=clock_timestamp(),last_error_code=NULL
    FROM candidate c WHERE j.id=c.id
    RETURNING j.id,j.claim_token,j.attempt_count,j.trace_id
$$;

CREATE FUNCTION veridex.chunk_input(job uuid, worker uuid, token uuid)
RETURNS TABLE (
    publication_id uuid, artifact_id uuid, artifact_sha256 text, previous_publication uuid,
    approval_id uuid, configuration text, payload text, document_id uuid, version_id uuid
)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT s.publication_id,s.artifact_id,s.artifact_sha256,s.previous_publication,
           s.approval_id,s.configuration,s.payload,j.document_id,j.version_id
    FROM veridex.processing_jobs j CROSS JOIN LATERAL veridex.chunk_source(j) s
    WHERE j.id=job AND j.worker_id=worker AND j.claim_token=token
      AND j.status='running' AND j.lease_expires_at>clock_timestamp() AND veridex.job_eligible(j)
$$;

CREATE FUNCTION veridex.commit_chunks(job uuid, worker uuid, token uuid, artifact uuid, digest text, body text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE item veridex.processing_jobs%ROWTYPE;
DECLARE source record;
DECLARE data jsonb;
BEGIN
    SELECT * INTO item FROM veridex.processing_jobs j WHERE j.id=job AND j.stage='chunk_document'
      AND j.worker_id=worker AND j.claim_token=token FOR UPDATE;
    IF NOT FOUND THEN RETURN 'stale'; END IF;
    IF item.status='succeeded' AND EXISTS (SELECT 1 FROM veridex.chunk_sets s WHERE s.job_id=job)
        THEN RETURN 'succeeded'; END IF;
    IF item.status<>'running' OR item.lease_expires_at<=clock_timestamp() THEN RETURN 'stale'; END IF;
    -- Share the per-document lock with M5 activation.
    PERFORM pg_advisory_xact_lock(hashtextextended(item.document_id::text,49315));
    SELECT * INTO source FROM veridex.chunk_source(item);
    IF NOT FOUND OR NOT veridex.job_eligible(item) THEN RETURN 'stale'; END IF;
    IF source.artifact_sha256<>encode(sha256(convert_to(source.payload,'UTF8')),'hex')
       OR body IS NULL OR octet_length(body)>67108864 OR digest IS NULL
       OR digest<>encode(sha256(convert_to(body,'UTF8')),'hex') THEN RETURN 'invalid'; END IF;
    data := body::jsonb;
    IF data->>'schema_version' IS DISTINCT FROM '1' OR data->>'id' IS DISTINCT FROM artifact::text
       OR data->>'document_id' IS DISTINCT FROM item.document_id::text
       OR data->>'version_id' IS DISTINCT FROM item.version_id::text
       OR data->>'asset_id' IS DISTINCT FROM item.asset_id::text
       OR data->>'corpus_id' IS DISTINCT FROM item.corpus_id::text
       OR data->>'publication_id' IS DISTINCT FROM source.publication_id::text
       OR data->>'artifact_id' IS DISTINCT FROM source.artifact_id::text
       OR data->>'artifact_sha256' IS DISTINCT FROM source.artifact_sha256
       OR data->'config' IS DISTINCT FROM source.configuration::jsonb
       OR data->'blocking_errors' IS DISTINCT FROM '[]'::jsonb
       OR jsonb_typeof(data->'chunks') IS DISTINCT FROM 'array'
       OR jsonb_array_length(data->'chunks')=0
       OR jsonb_path_exists(data,'$.chunks[*] ? (@.tokens < 1 || @.tokens > 768)')
       THEN RETURN 'invalid'; END IF;
    INSERT INTO veridex.chunk_sets VALUES
        (artifact,job,source.publication_id,source.configuration_sha256,digest,body);
    UPDATE veridex.processing_jobs SET status='succeeded',lease_expires_at=NULL,
        completed_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE id=job AND lease_expires_at>clock_timestamp() AND veridex.job_eligible(item);
    IF NOT FOUND THEN RAISE EXCEPTION 'chunk lease or authorization lost'; END IF;
    RETURN 'succeeded';
END
$$;
CREATE OR REPLACE FUNCTION veridex.job_eligible(j veridex.processing_jobs) RETURNS boolean
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM veridex.development_clearances c
        JOIN veridex.file_assets a ON a.id=c.asset_id
        JOIN veridex.document_versions v ON v.id=a.version_id
        JOIN veridex.documents d ON d.id=v.document_id
        JOIN veridex.corpora corpus ON corpus.id=d.corpus_id
        WHERE c.asset_id=j.asset_id AND c.stage=j.stage AND c.sha256=j.sha256
          AND c.revoked_at IS NULL AND (
              (j.stage='verify_registration' AND c.execution_scope='local_metadata'
               AND c.configuration_revision IS NULL)
              OR
              (j.stage='extract_document' AND c.execution_scope='local_extraction'
               AND c.configuration_revision='m4-baseline-v1')
              OR (j.stage IN ('normalize_document','publish_document')
                  AND c.execution_scope='local_normalization' AND c.configuration_revision='m5-v1')
              OR (j.stage='chunk_document' AND c.execution_scope='local_chunking'
                  AND c.configuration_revision='m6-v1' AND EXISTS (SELECT 1 FROM veridex.chunk_source(j)))
          )
          AND corpus.storage_mode='local' AND a.rights->>'storage'='local'
          AND a.sha256=j.sha256 AND a.byte_size>0 AND a.status='quarantined'
          AND v.id=j.version_id AND d.id=j.document_id AND corpus.id=j.corpus_id
    )
$$;
GRANT veridex_job_ops TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_job_ops;
ALTER FUNCTION veridex.claim_chunk(uuid,integer) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.chunk_input(uuid,uuid,uuid) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.commit_chunks(uuid,uuid,uuid,uuid,text,text) OWNER TO veridex_job_ops;
REVOKE CREATE ON SCHEMA veridex FROM veridex_job_ops;
REVOKE veridex_job_ops FROM CURRENT_USER;
REVOKE ALL ON FUNCTION veridex.claim_chunk(uuid,integer),veridex.chunk_input(uuid,uuid,uuid),
    veridex.commit_chunks(uuid,uuid,uuid,uuid,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.claim_chunk(uuid,integer),veridex.chunk_input(uuid,uuid,uuid),
    veridex.commit_chunks(uuid,uuid,uuid,uuid,text,text) TO veridex_worker;
COMMIT;
