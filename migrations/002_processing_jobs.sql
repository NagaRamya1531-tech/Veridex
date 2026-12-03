BEGIN;
CREATE ROLE veridex_worker NOLOGIN NOSUPERUSER NOBYPASSRLS;
CREATE ROLE veridex_job_ops NOLOGIN NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA veridex TO veridex_worker, veridex_job_ops;
GRANT veridex_job_ops TO CURRENT_USER;

CREATE TABLE veridex.processing_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_version smallint NOT NULL DEFAULT 1 CHECK (contract_version = 1),
    corpus_id uuid NOT NULL REFERENCES veridex.corpora,
    document_id uuid NOT NULL REFERENCES veridex.documents,
    version_id uuid NOT NULL REFERENCES veridex.document_versions,
    asset_id uuid NOT NULL REFERENCES veridex.file_assets,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    stage text NOT NULL DEFAULT 'verify_registration' CHECK (stage = 'verify_registration'),
    pipeline_revision integer NOT NULL DEFAULT 1 CHECK (pipeline_revision = 1),
    status text NOT NULL DEFAULT 'blocked'
        CHECK (status IN ('blocked','queued','running','succeeded','dead_letter','rejected')),
    attempt_count integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 10),
    available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    worker_id uuid,
    claim_token uuid,
    lease_expires_at timestamptz,
    trace_id uuid NOT NULL DEFAULT gen_random_uuid(),
    last_error_code text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    UNIQUE (asset_id, stage, pipeline_revision),
    CHECK (attempt_count BETWEEN 0 AND max_attempts),
    CHECK ((status = 'running') = (lease_expires_at IS NOT NULL)),
    CHECK (status <> 'running' OR (claim_token IS NOT NULL AND worker_id IS NOT NULL)),
    CHECK ((status IN ('succeeded','dead_letter','rejected')) = (completed_at IS NOT NULL))
);
CREATE INDEX job_due ON veridex.processing_jobs (available_at, id) WHERE status='queued';
CREATE INDEX job_expired ON veridex.processing_jobs (lease_expires_at, id) WHERE status='running';

CREATE TABLE veridex.development_clearances (
    asset_id uuid NOT NULL REFERENCES veridex.file_assets,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    stage text NOT NULL CHECK (stage = 'verify_registration'),
    execution_scope text NOT NULL CHECK (execution_scope = 'local_metadata'),
    approval_reference text NOT NULL CHECK (length(approval_reference) > 0),
    granted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    revoked_at timestamptz,
    PRIMARY KEY (asset_id, stage, execution_scope)
);
ALTER TABLE veridex.processing_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.development_clearances ENABLE ROW LEVEL SECURITY;

CREATE POLICY see_job ON veridex.processing_jobs FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.documents d WHERE d.id=document_id));
CREATE POLICY create_job ON veridex.processing_jobs FOR INSERT TO veridex_app
    WITH CHECK (EXISTS (
        SELECT 1 FROM veridex.file_assets a JOIN veridex.document_versions v ON v.id=a.version_id
        JOIN veridex.documents d ON d.id=v.document_id
        WHERE a.id=processing_jobs.asset_id AND v.id=processing_jobs.version_id
        AND d.id=processing_jobs.document_id AND d.corpus_id=processing_jobs.corpus_id
        AND a.sha256=processing_jobs.sha256 AND v.created_by=veridex.actor()
    ));
GRANT SELECT (id, document_id, version_id, asset_id, stage, status,
    attempt_count, max_attempts, available_at, last_error_code, created_at, completed_at)
    ON veridex.processing_jobs TO veridex_app;
GRANT INSERT (corpus_id, document_id, version_id, asset_id, sha256, trace_id)
    ON veridex.processing_jobs TO veridex_app;

CREATE POLICY operate_jobs ON veridex.processing_jobs TO veridex_job_ops USING (true);
CREATE POLICY read_clearances ON veridex.development_clearances FOR SELECT TO veridex_job_ops USING (true);
CREATE POLICY job_asset_read ON veridex.file_assets FOR SELECT TO veridex_job_ops USING (true);
CREATE POLICY job_version_read ON veridex.document_versions FOR SELECT TO veridex_job_ops USING (true);
CREATE POLICY job_document_read ON veridex.documents FOR SELECT TO veridex_job_ops USING (true);
CREATE POLICY job_corpus_read ON veridex.corpora FOR SELECT TO veridex_job_ops USING (true);
GRANT SELECT ON veridex.processing_jobs, veridex.development_clearances TO veridex_job_ops;
GRANT SELECT (id,version_id,sha256,byte_size,status,rights) ON veridex.file_assets TO veridex_job_ops;
GRANT SELECT (id,document_id) ON veridex.document_versions TO veridex_job_ops;
GRANT SELECT (id,corpus_id) ON veridex.documents TO veridex_job_ops;
GRANT SELECT (id,storage_mode) ON veridex.corpora TO veridex_job_ops;
GRANT UPDATE (status,attempt_count,available_at,worker_id,claim_token,lease_expires_at,
    last_error_code,updated_at,completed_at) ON veridex.processing_jobs TO veridex_job_ops;

CREATE FUNCTION veridex.job_eligible(j veridex.processing_jobs) RETURNS boolean
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM veridex.development_clearances c
        JOIN veridex.file_assets a ON a.id=c.asset_id
        JOIN veridex.document_versions v ON v.id=a.version_id
        JOIN veridex.documents d ON d.id=v.document_id
        JOIN veridex.corpora corpus ON corpus.id=d.corpus_id
        WHERE c.asset_id=j.asset_id AND c.stage=j.stage AND c.sha256=j.sha256
          AND c.revoked_at IS NULL AND c.execution_scope='local_metadata'
          AND corpus.storage_mode='local' AND a.rights->>'storage'='local'
          AND a.sha256=j.sha256 AND a.byte_size>0 AND a.status='quarantined'
          AND v.id=j.version_id AND d.id=j.document_id AND corpus.id=j.corpus_id
    )
$$;
REVOKE ALL ON FUNCTION veridex.job_eligible(veridex.processing_jobs) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.job_eligible(veridex.processing_jobs) TO veridex_job_ops;

CREATE FUNCTION veridex.maintain_jobs() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE recovered integer;
BEGIN
    -- Bounded maintenance keeps locks short and leaves active claim owners alone.
    WITH candidates AS (
        SELECT id, status, veridex.job_eligible(j) AS eligible, attempt_count >= max_attempts AS exhausted
        FROM veridex.processing_jobs j
        WHERE (status='running' AND lease_expires_at <= statement_timestamp())
           OR (status='queued' AND NOT veridex.job_eligible(j))
           OR (status='blocked' AND EXISTS (
               SELECT 1 FROM veridex.development_clearances c
               WHERE c.asset_id=j.asset_id AND c.stage=j.stage
           ))
        ORDER BY CASE WHEN status='running' THEN 0 ELSE 1 END, updated_at, id
        FOR UPDATE SKIP LOCKED LIMIT 32
    )
    UPDATE veridex.processing_jobs j SET
        status=CASE WHEN NOT c.eligible THEN 'rejected'
                    WHEN c.exhausted THEN 'dead_letter' ELSE 'queued' END,
        available_at=clock_timestamp(), lease_expires_at=NULL, updated_at=clock_timestamp(),
        claim_token=NULL, worker_id=NULL,
        last_error_code=CASE WHEN NOT c.eligible THEN 'clearance_denied'
                             WHEN c.status='running' THEN 'lease_expired' END,
        completed_at=CASE WHEN NOT c.eligible OR c.exhausted THEN clock_timestamp() END
    FROM candidates c WHERE j.id=c.id;
    GET DIAGNOSTICS recovered = ROW_COUNT;
    RETURN recovered;
END
$$;

CREATE FUNCTION veridex.claim_job(worker uuid, lease_seconds integer)
RETURNS TABLE (job_id uuid, token uuid, attempt integer, trace uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    WITH candidate AS (
        SELECT j.id FROM veridex.processing_jobs j
        WHERE j.status='queued' AND j.available_at <= statement_timestamp()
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

CREATE FUNCTION veridex.job_dispatch(job uuid, worker uuid, token uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM veridex.processing_jobs j WHERE j.id=job AND j.worker_id=worker
          AND j.claim_token=token AND j.status='running' AND j.lease_expires_at>clock_timestamp()
          AND veridex.job_eligible(j)
    )
$$;

CREATE FUNCTION veridex.finish_job(job uuid, worker uuid, token uuid, outcome text, delay_ms integer)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE item veridex.processing_jobs%ROWTYPE;
DECLARE result text;
BEGIN
    IF outcome IS NULL OR outcome NOT IN ('verified','temporary_failure','deadline_exceeded','permanent_failure','clearance_denied')
       OR delay_ms IS NULL OR delay_ms NOT BETWEEN 0 AND 60000 THEN RETURN 'invalid'; END IF;
    SELECT * INTO item FROM veridex.processing_jobs j WHERE j.id=job
        AND j.worker_id=worker AND j.claim_token=token FOR UPDATE;
    IF NOT FOUND THEN RETURN 'stale'; END IF;
    IF item.status IN ('succeeded','dead_letter','rejected') THEN RETURN item.status; END IF;
    IF item.status <> 'running' OR item.lease_expires_at <= clock_timestamp() THEN RETURN 'stale'; END IF;
    result := CASE
        WHEN NOT veridex.job_eligible(item) OR outcome='clearance_denied' THEN 'rejected'
        WHEN outcome='verified' THEN 'succeeded'
        WHEN outcome='permanent_failure' OR item.attempt_count>=item.max_attempts THEN 'dead_letter'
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

CREATE FUNCTION veridex.job_metrics()
RETURNS TABLE (depth bigint, oldest_seconds double precision, dead_letters bigint, expired bigint)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT count(*) FILTER (WHERE status='queued' AND available_at <= clock_timestamp()
                              AND veridex.job_eligible(j)),
        COALESCE(extract(epoch FROM clock_timestamp()-min(available_at)
          FILTER (WHERE status='queued' AND available_at <= clock_timestamp()
                    AND veridex.job_eligible(j))),0)::double precision,
        count(*) FILTER (WHERE status='dead_letter'),
        count(*) FILTER (WHERE status='running' AND lease_expires_at<=clock_timestamp())
    FROM veridex.processing_jobs j
$$;

GRANT CREATE ON SCHEMA veridex TO veridex_job_ops;
ALTER FUNCTION veridex.maintain_jobs() OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.claim_job(uuid,integer) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.job_dispatch(uuid,uuid,uuid) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.finish_job(uuid,uuid,uuid,text,integer) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.job_metrics() OWNER TO veridex_job_ops;
REVOKE CREATE ON SCHEMA veridex FROM veridex_job_ops;
REVOKE ALL ON FUNCTION veridex.maintain_jobs(), veridex.claim_job(uuid,integer),
    veridex.job_dispatch(uuid,uuid,uuid), veridex.finish_job(uuid,uuid,uuid,text,integer),
    veridex.job_metrics() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.maintain_jobs(), veridex.claim_job(uuid,integer),
    veridex.job_dispatch(uuid,uuid,uuid), veridex.finish_job(uuid,uuid,uuid,text,integer),
    veridex.job_metrics() TO veridex_worker;
REVOKE veridex_job_ops FROM CURRENT_USER;
COMMIT;
