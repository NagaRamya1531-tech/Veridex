BEGIN;

ALTER TABLE veridex.processing_jobs DROP CONSTRAINT processing_jobs_stage_check;
ALTER TABLE veridex.processing_jobs ADD CHECK (
    stage IN ('verify_registration','extract_document','normalize_document','publish_document')
);
ALTER TABLE veridex.development_clearances DROP CONSTRAINT development_clearances_check;
ALTER TABLE veridex.development_clearances ADD CHECK (
    (stage='verify_registration' AND execution_scope='local_metadata' AND configuration_revision IS NULL)
    OR (stage='extract_document' AND execution_scope='local_extraction' AND configuration_revision IS NOT NULL)
    OR (stage IN ('normalize_document','publish_document') AND execution_scope='local_normalization'
        AND configuration_revision IS NOT DISTINCT FROM 'm5-v1')
);

CREATE TABLE veridex.canonical_artifacts (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL UNIQUE REFERENCES veridex.processing_jobs,
    document_id uuid NOT NULL,
    version_id uuid NOT NULL,
    extraction_id uuid NOT NULL REFERENCES veridex.extraction_artifacts,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    revision text NOT NULL CHECK (revision='m5-v1'),
    payload text NOT NULL CHECK (octet_length(payload)<=33554432),
    UNIQUE (extraction_id, revision),
    UNIQUE (document_id,id),
    FOREIGN KEY (document_id,version_id) REFERENCES veridex.document_versions(document_id,id)
);
CREATE TABLE veridex.canonical_approvals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    artifact_id uuid NOT NULL REFERENCES veridex.canonical_artifacts,
    artifact_sha256 text NOT NULL,
    actor_id uuid NOT NULL,
    previous_publication uuid,
    revoked_at timestamptz
);
CREATE UNIQUE INDEX canonical_one_live_approval ON veridex.canonical_approvals(artifact_id)
    WHERE revoked_at IS NULL;
CREATE TABLE veridex.canonical_publications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL,
    artifact_id uuid NOT NULL UNIQUE,
    approval_id uuid NOT NULL UNIQUE REFERENCES veridex.canonical_approvals,
    job_id uuid NOT NULL UNIQUE REFERENCES veridex.processing_jobs,
    previous_publication uuid,
    published_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (document_id,id),
    FOREIGN KEY (document_id,artifact_id) REFERENCES veridex.canonical_artifacts(document_id,id),
    FOREIGN KEY (document_id,previous_publication) REFERENCES veridex.canonical_publications(document_id,id)
);
ALTER TABLE veridex.canonical_approvals ADD FOREIGN KEY (previous_publication)
    REFERENCES veridex.canonical_publications;
CREATE TABLE veridex.current_canonical_publications (
    document_id uuid PRIMARY KEY,
    publication_id uuid NOT NULL,
    FOREIGN KEY (document_id,publication_id) REFERENCES veridex.canonical_publications(document_id,id)
);

CREATE TABLE veridex.document_relationships (
    id uuid PRIMARY KEY,
    corpus_id uuid NOT NULL REFERENCES veridex.corpora,
    source_document uuid NOT NULL REFERENCES veridex.documents,
    target_document uuid NOT NULL REFERENCES veridex.documents,
    kind text NOT NULL CHECK (kind IN ('references','amends','parent_of','supports','project_record')),
    evidence text NOT NULL CHECK (length(evidence)>0),
    CHECK (source_document<>target_document),
    UNIQUE (source_document,target_document,kind)
);
ALTER TABLE veridex.documents ADD UNIQUE (corpus_id,id);
ALTER TABLE veridex.document_relationships
    ADD FOREIGN KEY (corpus_id,source_document) REFERENCES veridex.documents(corpus_id,id),
    ADD FOREIGN KEY (corpus_id,target_document) REFERENCES veridex.documents(corpus_id,id);
ALTER TABLE veridex.document_relationships ENABLE ROW LEVEL SECURITY;
CREATE POLICY canonical_relationship_read ON veridex.document_relationships FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.documents d WHERE d.id=source_document)
        AND EXISTS (SELECT 1 FROM veridex.documents d WHERE d.id=target_document));
GRANT SELECT ON veridex.document_relationships TO veridex_app;

CREATE VIEW veridex.canonical_version_states AS
    SELECT v.id AS version_id, CASE
        WHEN current.publication_id=p.id THEN 'published'
        WHEN p.id IS NOT NULL THEN 'superseded'
        WHEN EXISTS (
            SELECT 1 FROM veridex.processing_jobs j WHERE j.version_id=v.id
                AND j.stage IN ('normalize_document','publish_document')
                AND j.status IN ('rejected','dead_letter')
        ) THEN 'rejected'
        WHEN approval.id IS NOT NULL THEN 'ready_for_publication'
        WHEN a.id IS NOT NULL THEN 'validated'
        WHEN EXISTS (
            SELECT 1 FROM veridex.processing_jobs j WHERE j.version_id=v.id
                AND j.stage='normalize_document' AND j.status='running'
        ) THEN 'normalizing'
        ELSE 'draft' END AS state
    FROM veridex.document_versions v
    LEFT JOIN veridex.canonical_artifacts a ON a.version_id=v.id
    LEFT JOIN veridex.canonical_approvals approval ON approval.artifact_id=a.id
        AND approval.revoked_at IS NULL AND approval.artifact_sha256=a.sha256
    LEFT JOIN veridex.canonical_publications p ON p.artifact_id=a.id
    LEFT JOIN veridex.current_canonical_publications current ON current.document_id=v.document_id;

ALTER TABLE veridex.canonical_artifacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.canonical_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.canonical_publications ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.current_canonical_publications ENABLE ROW LEVEL SECURITY;
CREATE POLICY canonical_ops ON veridex.canonical_artifacts TO veridex_job_ops USING (true);
CREATE POLICY approval_ops ON veridex.canonical_approvals FOR SELECT TO veridex_job_ops USING (true);
CREATE POLICY publication_ops ON veridex.canonical_publications TO veridex_job_ops USING (true);
CREATE POLICY current_ops ON veridex.current_canonical_publications TO veridex_job_ops USING (true);
CREATE POLICY extraction_normalization_read ON veridex.extraction_artifacts FOR SELECT TO veridex_job_ops USING (true);
CREATE POLICY canonical_history ON veridex.canonical_publications FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.documents d WHERE d.id=document_id));
CREATE POLICY current_canonical_read ON veridex.current_canonical_publications FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.documents d WHERE d.id=document_id));
CREATE POLICY canonical_payload_read ON veridex.canonical_artifacts FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.canonical_publications p WHERE p.artifact_id=canonical_artifacts.id));
GRANT SELECT ON veridex.canonical_artifacts,veridex.canonical_publications,
    veridex.current_canonical_publications TO veridex_app;
GRANT SELECT,INSERT ON veridex.canonical_artifacts,veridex.canonical_publications TO veridex_job_ops;
GRANT SELECT,INSERT,UPDATE ON veridex.current_canonical_publications TO veridex_job_ops;
GRANT SELECT ON veridex.extraction_artifacts,veridex.canonical_approvals TO veridex_job_ops;
GRANT SELECT (ordinal) ON veridex.document_versions TO veridex_job_ops;
GRANT SELECT (owner_id) ON veridex.documents TO veridex_job_ops;
GRANT SELECT ON veridex.corpus_grants TO veridex_job_ops;
CREATE POLICY publication_membership ON veridex.corpus_grants FOR SELECT TO veridex_job_ops USING (true);

CREATE FUNCTION veridex.canonical_claim(worker uuid, lease_seconds integer)
RETURNS TABLE (job_id uuid, token uuid, attempt integer, trace uuid)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    WITH candidate AS (
        SELECT j.id FROM veridex.processing_jobs j
        WHERE j.stage IN ('normalize_document','publish_document')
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

CREATE FUNCTION veridex.canonical_input(job uuid, worker uuid, token uuid)
RETURNS TABLE (stage text, extraction_id uuid, digest text, payload text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT j.stage,e.id,e.artifact_sha256,
        CASE WHEN j.stage='normalize_document' THEN e.payload END
    FROM veridex.processing_jobs j
    JOIN veridex.extraction_artifacts e ON e.asset_id=j.asset_id
    JOIN veridex.processing_jobs x ON x.id=e.job_id
    WHERE j.id=job AND j.worker_id=worker AND j.claim_token=token
      AND j.status='running' AND j.lease_expires_at>clock_timestamp()
      AND j.stage IN ('normalize_document','publish_document') AND veridex.job_eligible(j)
      AND x.status='succeeded' AND x.stage='extract_document'
      AND x.document_id=j.document_id AND x.version_id=j.version_id AND x.corpus_id=j.corpus_id
      AND e.source_sha256=j.sha256 AND e.configuration_revision='m4-baseline-v1'
      AND e.artifact_sha256=encode(sha256(convert_to(e.payload,'UTF8')),'hex')
      AND e.payload::jsonb->>'completeness'='complete'
$$;

CREATE FUNCTION veridex.commit_canonical(
    job uuid, worker uuid, token uuid, artifact uuid, digest text, body text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE item veridex.processing_jobs%ROWTYPE;
DECLARE source record;
DECLARE data jsonb;
BEGIN
    SELECT * INTO item FROM veridex.processing_jobs j WHERE j.id=job FOR UPDATE;
    SELECT * INTO source FROM veridex.canonical_input(job,worker,token);
    IF NOT FOUND OR source.stage<>'normalize_document' THEN RETURN 'stale'; END IF;
    IF digest IS NULL OR body IS NULL OR octet_length(body)>33554432
       OR digest<>encode(sha256(convert_to(body,'UTF8')),'hex') THEN RETURN 'invalid'; END IF;
    data := body::jsonb;
    IF data->>'schema_version' IS DISTINCT FROM '1'
        OR data->>'document_id' IS DISTINCT FROM item.document_id::text
        OR data->>'corpus_id' IS DISTINCT FROM item.corpus_id::text
        OR data#>>'{version,id}' IS DISTINCT FROM item.version_id::text
        OR data#>>'{version,asset_id}' IS DISTINCT FROM item.asset_id::text
        OR data#>>'{version,original_sha256}' IS DISTINCT FROM item.sha256
        OR data#>>'{version,extraction_id}' IS DISTINCT FROM source.extraction_id::text
        OR data#>>'{version,extraction_sha256}' IS DISTINCT FROM source.digest
        OR data#>>'{version,normalization_revision}' IS DISTINCT FROM 'm5-v1'
        OR data#>>'{version,completeness}' IS DISTINCT FROM 'complete'
        OR data#>>'{version,expected}' IS NULL
        OR data#>>'{version,expected}' IS DISTINCT FROM data#>>'{version,covered}'
        OR jsonb_typeof(data#>'{version,elements}') IS DISTINCT FROM 'array'
        OR jsonb_array_length(data#>'{version,elements}')=0
        OR jsonb_path_exists(data,'$.version.warnings[*] ? (@.blocking == true)')
        THEN RETURN 'invalid'; END IF;
    INSERT INTO veridex.canonical_artifacts
    VALUES(artifact,job,item.document_id,item.version_id,source.extraction_id,digest,'m5-v1',body);
    UPDATE veridex.processing_jobs SET status='succeeded',lease_expires_at=NULL,
        completed_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE id=job AND lease_expires_at>clock_timestamp() AND veridex.job_eligible(item);
    IF NOT FOUND THEN RAISE EXCEPTION 'normalization fence expired'; END IF;
    RETURN 'succeeded';
END
$$;

CREATE FUNCTION veridex.activate_canonical(job uuid, worker uuid, token uuid)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE item veridex.processing_jobs%ROWTYPE;
DECLARE source record;
DECLARE candidate veridex.canonical_artifacts%ROWTYPE;
DECLARE approval veridex.canonical_approvals%ROWTYPE;
DECLARE previous uuid;
DECLARE publication uuid;
BEGIN
    SELECT * INTO item FROM veridex.processing_jobs j WHERE j.id=job AND j.stage='publish_document'
        AND j.worker_id=worker AND j.claim_token=token FOR UPDATE;
    IF NOT FOUND THEN RETURN 'stale'; END IF;
    IF item.status='succeeded' AND EXISTS (
        SELECT 1 FROM veridex.canonical_publications p WHERE p.job_id=job
    ) THEN RETURN 'succeeded'; END IF;
    -- Serialize all publication attempts for one document using a transaction lock.
    PERFORM pg_advisory_xact_lock(hashtextextended(item.document_id::text,49315));
    SELECT * INTO source FROM veridex.canonical_input(job,worker,token);
    IF NOT FOUND THEN RETURN 'stale'; END IF;
    SELECT * INTO candidate FROM veridex.canonical_artifacts a
        WHERE a.extraction_id=source.extraction_id AND a.document_id=item.document_id
          AND a.version_id=item.version_id AND a.sha256=encode(sha256(convert_to(a.payload,'UTF8')),'hex')
          AND a.payload::jsonb#>>'{version,extraction_sha256}'=source.digest;
    IF NOT FOUND THEN RETURN 'invalid'; END IF;
    SELECT * INTO approval FROM veridex.canonical_approvals a
        WHERE a.artifact_id=candidate.id AND a.artifact_sha256=candidate.sha256 AND a.revoked_at IS NULL;
    IF NOT FOUND OR NOT veridex.canonical_approver(item.document_id,approval.actor_id) THEN RETURN 'invalid'; END IF;
    SELECT publication_id INTO previous FROM veridex.current_canonical_publications WHERE document_id=item.document_id;
    IF previous IS DISTINCT FROM approval.previous_publication OR EXISTS (
        SELECT 1 FROM veridex.canonical_publications p
        JOIN veridex.canonical_artifacts a ON a.id=p.artifact_id
        JOIN veridex.document_versions old ON old.id=a.version_id
        JOIN veridex.document_versions new ON new.id=item.version_id
        WHERE p.id=previous AND old.ordinal>=new.ordinal
    ) THEN RETURN 'invalid'; END IF;
    INSERT INTO veridex.canonical_publications(document_id,artifact_id,approval_id,job_id,previous_publication)
        VALUES(item.document_id,candidate.id,approval.id,job,previous) RETURNING id INTO publication;
    INSERT INTO veridex.current_canonical_publications VALUES(item.document_id,publication)
        ON CONFLICT(document_id) DO UPDATE SET publication_id=excluded.publication_id;
    UPDATE veridex.processing_jobs SET status='succeeded',lease_expires_at=NULL,
        completed_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE id=job AND lease_expires_at>clock_timestamp() AND veridex.job_eligible(item)
      AND veridex.canonical_approver(item.document_id,approval.actor_id)
      AND EXISTS (
          SELECT 1 FROM veridex.canonical_approvals a WHERE a.id=approval.id
              AND a.revoked_at IS NULL AND a.artifact_id=candidate.id
              AND a.artifact_sha256=candidate.sha256 AND a.actor_id=approval.actor_id
              AND a.previous_publication IS NOT DISTINCT FROM previous
      );
    IF NOT FOUND THEN RAISE EXCEPTION 'publication fence or approval lost'; END IF;
    RETURN 'succeeded';
END
$$;

CREATE FUNCTION veridex.canonical_approver(document uuid, actor uuid) RETURNS boolean
LANGUAGE sql VOLATILE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM veridex.documents d JOIN veridex.corpus_grants g ON g.corpus_id=d.corpus_id
        WHERE d.id=document AND d.owner_id=actor AND g.actor_id=actor AND g.can_create
    )
$$;
REVOKE ALL ON FUNCTION veridex.canonical_approver(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.canonical_approver(uuid,uuid) TO veridex_job_ops;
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
          )
          AND corpus.storage_mode='local' AND a.rights->>'storage'='local'
          AND a.sha256=j.sha256 AND a.byte_size>0 AND a.status='quarantined'
          AND v.id=j.version_id AND d.id=j.document_id AND corpus.id=j.corpus_id
    )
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
    IF item.stage<>'verify_registration' AND outcome='verified' THEN RETURN 'invalid'; END IF;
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

GRANT veridex_job_ops TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_job_ops;
ALTER FUNCTION veridex.canonical_claim(uuid,integer) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.canonical_input(uuid,uuid,uuid) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.commit_canonical(uuid,uuid,uuid,uuid,text,text) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.activate_canonical(uuid,uuid,uuid) OWNER TO veridex_job_ops;
REVOKE CREATE ON SCHEMA veridex FROM veridex_job_ops;
REVOKE veridex_job_ops FROM CURRENT_USER;
REVOKE ALL ON FUNCTION veridex.canonical_claim(uuid,integer),veridex.canonical_input(uuid,uuid,uuid),
    veridex.commit_canonical(uuid,uuid,uuid,uuid,text,text),veridex.activate_canonical(uuid,uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.canonical_claim(uuid,integer),veridex.canonical_input(uuid,uuid,uuid),
    veridex.commit_canonical(uuid,uuid,uuid,uuid,text,text),veridex.activate_canonical(uuid,uuid,uuid) TO veridex_worker;
COMMIT;
