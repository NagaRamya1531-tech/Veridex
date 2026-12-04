BEGIN;

ALTER TABLE veridex.processing_jobs DROP CONSTRAINT processing_jobs_stage_check;
ALTER TABLE veridex.processing_jobs ADD CHECK (stage IN ('verify_registration','extract_document'));
ALTER TABLE veridex.development_clearances DROP CONSTRAINT development_clearances_stage_check;
ALTER TABLE veridex.development_clearances DROP CONSTRAINT development_clearances_execution_scope_check;
ALTER TABLE veridex.development_clearances ADD COLUMN configuration_revision text;
ALTER TABLE veridex.development_clearances ADD CHECK (
    (stage='verify_registration' AND execution_scope='local_metadata' AND configuration_revision IS NULL)
    OR (stage='extract_document' AND execution_scope='local_extraction' AND configuration_revision IS NOT NULL)
);
CREATE TABLE veridex.extraction_artifacts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id uuid NOT NULL UNIQUE REFERENCES veridex.processing_jobs,
    asset_id uuid NOT NULL REFERENCES veridex.file_assets,
    source_sha256 text NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    configuration_revision text NOT NULL CHECK (configuration_revision='m4-baseline-v1'),
    artifact_sha256 text NOT NULL CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    payload text NOT NULL CHECK (octet_length(payload) <= 16777216),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (asset_id, configuration_revision)
);
ALTER TABLE veridex.extraction_artifacts ENABLE ROW LEVEL SECURITY;
CREATE POLICY write_artifact ON veridex.extraction_artifacts FOR INSERT TO veridex_job_ops
    WITH CHECK (true);
GRANT INSERT ON veridex.extraction_artifacts TO veridex_job_ops;
GRANT SELECT (object_key,media_type) ON veridex.file_assets TO veridex_job_ops;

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
          )
          AND corpus.storage_mode='local' AND a.rights->>'storage'='local'
          AND a.sha256=j.sha256 AND a.byte_size>0 AND a.status='quarantined'
          AND v.id=j.version_id AND d.id=j.document_id AND corpus.id=j.corpus_id
    )
$$;
CREATE OR REPLACE FUNCTION veridex.claim_job(worker uuid, lease_seconds integer)
RETURNS TABLE (job_id uuid, token uuid, attempt integer, trace uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    WITH candidate AS (
        SELECT j.id FROM veridex.processing_jobs j
        WHERE j.stage='verify_registration' AND j.status='queued' AND j.available_at <= statement_timestamp()
          AND j.attempt_count < j.max_attempts AND veridex.job_eligible(j)
          AND worker IS NOT NULL AND lease_seconds BETWEEN 1 AND 300
        ORDER BY j.available_at, j.id FOR UPDATE SKIP LOCKED LIMIT 1
    )
    UPDATE veridex.processing_jobs j SET status='running', worker_id=worker,
        claim_token=gen_random_uuid(), lease_expires_at=clock_timestamp()+make_interval(secs=>lease_seconds),
        attempt_count=attempt_count+1, updated_at=clock_timestamp(), last_error_code=NULL
    FROM candidate c WHERE j.id=c.id
    RETURNING j.id,j.claim_token,j.attempt_count,j.trace_id
$$;

CREATE FUNCTION veridex.claim_extraction(worker uuid, lease_seconds integer)
RETURNS TABLE (job_id uuid, token uuid, attempt integer, trace uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    WITH candidate AS (
        SELECT j.id FROM veridex.processing_jobs j
        WHERE j.stage='extract_document' AND j.status='queued' AND j.available_at <= statement_timestamp()
          AND j.attempt_count < j.max_attempts AND veridex.job_eligible(j)
          AND worker IS NOT NULL AND lease_seconds BETWEEN 1 AND 300
        ORDER BY j.available_at, j.id FOR UPDATE SKIP LOCKED LIMIT 1
    )
    UPDATE veridex.processing_jobs j SET status='running', worker_id=worker,
        claim_token=gen_random_uuid(), lease_expires_at=clock_timestamp()+make_interval(secs=>lease_seconds),
        attempt_count=attempt_count+1, updated_at=clock_timestamp(), last_error_code=NULL
    FROM candidate c WHERE j.id=c.id
    RETURNING j.id,j.claim_token,j.attempt_count,j.trace_id
$$;

CREATE OR REPLACE FUNCTION veridex.finish_job(job uuid, worker uuid, token uuid, outcome text, delay_ms integer)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE item veridex.processing_jobs%ROWTYPE;
DECLARE result text;
BEGIN
    IF outcome IS NULL OR outcome NOT IN ('verified','temporary_failure','deadline_exceeded','permanent_failure','clearance_denied','partial_extraction','unsupported_extraction')
       OR delay_ms IS NULL OR delay_ms NOT BETWEEN 0 AND 60000 THEN RETURN 'invalid'; END IF;
    SELECT * INTO item FROM veridex.processing_jobs j WHERE j.id=job
        AND j.worker_id=worker AND j.claim_token=token FOR UPDATE;
    IF NOT FOUND THEN RETURN 'stale'; END IF;
    IF item.stage='extract_document' AND outcome='verified' THEN RETURN 'invalid'; END IF;
    IF item.status IN ('succeeded','dead_letter','rejected') THEN RETURN item.status; END IF;
    IF item.status <> 'running' OR item.lease_expires_at <= clock_timestamp() THEN RETURN 'stale'; END IF;
    result := CASE
        WHEN NOT veridex.job_eligible(item) OR outcome='clearance_denied' THEN 'rejected'
        WHEN outcome='verified' THEN 'succeeded'
        WHEN outcome IN ('permanent_failure','partial_extraction','unsupported_extraction') OR item.attempt_count>=item.max_attempts THEN 'dead_letter'
        ELSE 'queued' END;
    UPDATE veridex.processing_jobs j SET status=result, updated_at=clock_timestamp(),
        available_at=clock_timestamp()+make_interval(secs=>delay_ms/1000.0),
        lease_expires_at=NULL,
        completed_at=CASE WHEN result<>'queued' THEN clock_timestamp() END,
        last_error_code=CASE WHEN result='rejected' THEN 'clearance_denied'
                             WHEN outcome<>'verified' THEN outcome END
    WHERE j.id=job;
    RETURN result;
END
$$;

CREATE FUNCTION veridex.extraction_input(job uuid, worker uuid, token uuid)
RETURNS TABLE (object_key uuid, source_sha256 text, byte_size bigint, media_type text,
               corpus_id uuid, document_id uuid, version_id uuid, asset_id uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT a.object_key,j.sha256,a.byte_size,a.media_type,j.corpus_id,j.document_id,j.version_id,j.asset_id
    FROM veridex.processing_jobs j JOIN veridex.file_assets a ON a.id=j.asset_id
    WHERE j.id=job AND j.stage='extract_document' AND j.worker_id=worker AND j.claim_token=token
      AND j.status='running' AND j.lease_expires_at>clock_timestamp() AND veridex.job_eligible(j)
$$;

CREATE FUNCTION veridex.publish_extraction(job uuid, worker uuid, token uuid, digest text, body text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE item veridex.processing_jobs%ROWTYPE;
DECLARE artifact jsonb;
BEGIN
    SELECT * INTO item FROM veridex.processing_jobs j WHERE j.id=job AND j.worker_id=worker
      AND j.claim_token=token AND j.stage='extract_document' FOR UPDATE;
    IF NOT FOUND THEN RETURN 'stale'; END IF;
    IF item.status='succeeded' THEN RETURN 'succeeded'; END IF;
    IF item.status<>'running' OR item.lease_expires_at<=clock_timestamp()
       OR NOT veridex.job_eligible(item) THEN RETURN 'stale'; END IF;
    IF body IS NULL OR octet_length(body)>16777216 OR digest IS NULL
       OR digest<>encode(sha256(convert_to(body,'UTF8')),'hex') THEN RETURN 'invalid'; END IF;
    artifact := body::jsonb;
    IF artifact->>'completeness' IS DISTINCT FROM 'complete'
       OR artifact->>'schema_version' IS DISTINCT FROM '1'
       OR artifact->>'source_sha256' IS DISTINCT FROM item.sha256
       OR artifact->>'asset_id' IS DISTINCT FROM item.asset_id::text
       OR artifact->>'version_id' IS DISTINCT FROM item.version_id::text
       OR artifact->>'document_id' IS DISTINCT FROM item.document_id::text
       OR artifact->>'corpus_id' IS DISTINCT FROM item.corpus_id::text
       OR artifact->>'configuration_revision' IS DISTINCT FROM 'm4-baseline-v1'
       OR jsonb_typeof(artifact->'elements') IS DISTINCT FROM 'array'
       OR artifact->>'expected' IS DISTINCT FROM artifact->>'covered'
       THEN RETURN 'invalid'; END IF;
    IF item.lease_expires_at<=clock_timestamp() OR NOT veridex.job_eligible(item) THEN
        RETURN 'stale';
    END IF;
    INSERT INTO veridex.extraction_artifacts(job_id,asset_id,source_sha256,
       configuration_revision,artifact_sha256,payload)
    VALUES(job,item.asset_id,item.sha256,'m4-baseline-v1',digest,body);
    UPDATE veridex.processing_jobs SET status='succeeded', lease_expires_at=NULL,
        completed_at=clock_timestamp(), updated_at=clock_timestamp(), last_error_code=NULL
    WHERE id=job AND lease_expires_at>clock_timestamp()
      AND veridex.job_eligible(item);
    IF NOT FOUND THEN
        RAISE EXCEPTION 'extraction lease or clearance lost before commit';
    END IF;
    RETURN 'succeeded';
END
$$;
GRANT veridex_job_ops TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_job_ops;
ALTER FUNCTION veridex.claim_extraction(uuid,integer) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.extraction_input(uuid,uuid,uuid) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.publish_extraction(uuid,uuid,uuid,text,text) OWNER TO veridex_job_ops;
REVOKE CREATE ON SCHEMA veridex FROM veridex_job_ops;
REVOKE veridex_job_ops FROM CURRENT_USER;
REVOKE ALL ON FUNCTION veridex.claim_extraction(uuid,integer),
    veridex.extraction_input(uuid,uuid,uuid),
    veridex.publish_extraction(uuid,uuid,uuid,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.claim_extraction(uuid,integer),
    veridex.extraction_input(uuid,uuid,uuid),
    veridex.publish_extraction(uuid,uuid,uuid,text,text) TO veridex_worker;
COMMIT;
