BEGIN;
ALTER TABLE veridex.processing_jobs DROP CONSTRAINT processing_jobs_stage_check;
ALTER TABLE veridex.processing_jobs ADD CHECK (
    stage IN ('verify_registration','extract_document','normalize_document','publish_document',
              'chunk_document','embed_chunk_set')
);
DROP INDEX veridex.processing_legacy_stage_unique;
CREATE UNIQUE INDEX processing_legacy_stage_unique
    ON veridex.processing_jobs(asset_id,stage,pipeline_revision)
    WHERE stage NOT IN ('chunk_document','embed_chunk_set');
ALTER TABLE veridex.development_clearances DROP CONSTRAINT development_clearances_check;
ALTER TABLE veridex.development_clearances ADD CHECK (
    (stage='verify_registration' AND execution_scope='local_metadata' AND configuration_revision IS NULL)
    OR (stage='extract_document' AND execution_scope='local_extraction' AND configuration_revision IS NOT NULL)
    OR (stage IN ('normalize_document','publish_document') AND execution_scope='local_normalization'
        AND configuration_revision IS NOT DISTINCT FROM 'm5-v1')
    OR (stage='chunk_document' AND execution_scope='local_chunking'
        AND configuration_revision IS NOT DISTINCT FROM 'm6-v1')
    OR (stage='embed_chunk_set' AND execution_scope='local_fake_embeddings'
        AND configuration_revision IS NOT DISTINCT FROM 'm7-v1')
);
CREATE TABLE veridex.embedding_requests (
    job_id uuid PRIMARY KEY REFERENCES veridex.processing_jobs,
    chunk_set_id uuid NOT NULL REFERENCES veridex.chunk_sets,
    chunk_set_sha256 text NOT NULL CHECK (chunk_set_sha256 ~ '^[0-9a-f]{64}$'),
    configuration text NOT NULL CHECK (octet_length(configuration)<=4096),
    configuration_sha256 text NOT NULL CHECK (
        configuration_sha256=encode(sha256(convert_to(configuration,'UTF8')),'hex')
    ),
    UNIQUE (chunk_set_id,configuration_sha256),
    CHECK ((configuration::jsonb->>'provider') IS NOT DISTINCT FROM 'fake'),
    CHECK ((configuration::jsonb->>'destination') IS NOT DISTINCT FROM 'offline'),
    CHECK ((configuration::jsonb->>'model') IS NOT DISTINCT FROM 'fake-v1'),
    CHECK ((configuration::jsonb->>'revision') IS NOT DISTINCT FROM 'm7-v1')
);
CREATE TABLE veridex.embedding_sets (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL UNIQUE REFERENCES veridex.embedding_requests,
    chunk_set_id uuid NOT NULL REFERENCES veridex.chunk_sets,
    configuration_sha256 text NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    manifest text NOT NULL CHECK (octet_length(manifest)<=8388608),
    vectors bytea NOT NULL CHECK (octet_length(vectors)<=33554432),
    UNIQUE (chunk_set_id,configuration_sha256)
);
ALTER TABLE veridex.embedding_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.embedding_sets ENABLE ROW LEVEL SECURITY;
CREATE POLICY read_embedding_requests ON veridex.embedding_requests FOR SELECT TO veridex_job_ops USING (true);
CREATE POLICY operate_embedding_sets ON veridex.embedding_sets TO veridex_job_ops USING (true);
GRANT SELECT ON veridex.embedding_requests TO veridex_job_ops;
GRANT SELECT,INSERT ON veridex.embedding_sets TO veridex_job_ops;

CREATE FUNCTION veridex.embedding_source(j veridex.processing_jobs)
RETURNS TABLE (
    chunk_id uuid, publication_id uuid, digest text,
    configuration text, configuration_sha256 text, payload text
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT s.id,s.publication_id,s.sha256,r.configuration,r.configuration_sha256,s.payload
    FROM veridex.embedding_requests r
    JOIN veridex.chunk_sets s ON s.id=r.chunk_set_id AND s.sha256=r.chunk_set_sha256
    JOIN veridex.processing_jobs x ON x.id=s.job_id
    WHERE j.stage='embed_chunk_set' AND r.job_id=j.id
      AND x.stage='chunk_document' AND x.status='succeeded'
      AND x.corpus_id=j.corpus_id AND x.document_id=j.document_id
      AND x.version_id=j.version_id AND x.asset_id=j.asset_id AND x.sha256=j.sha256
      AND veridex.job_eligible(x)
$$;
REVOKE ALL ON FUNCTION veridex.embedding_source(veridex.processing_jobs) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.embedding_source(veridex.processing_jobs) TO veridex_job_ops;

CREATE FUNCTION veridex.embedding_input(job uuid, worker uuid, token uuid)
RETURNS TABLE (digest text, configuration text, payload text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT s.digest,s.configuration,s.payload
    FROM veridex.processing_jobs j CROSS JOIN LATERAL veridex.embedding_source(j) s
    WHERE j.id=job AND j.worker_id=worker AND j.claim_token=token
      AND j.status='running' AND j.lease_expires_at>clock_timestamp() AND veridex.job_eligible(j)
$$;

CREATE FUNCTION veridex.commit_embeddings(
    job uuid, worker uuid, token uuid, artifact uuid, fingerprint text, body text, packed bytea
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE item veridex.processing_jobs%ROWTYPE;
DECLARE source record;
DECLARE data jsonb;
DECLARE input_chunks jsonb;
DECLARE dimensions integer;
DECLARE vector_bytes integer;
BEGIN
    SELECT * INTO item FROM veridex.processing_jobs j WHERE j.id=job AND j.stage='embed_chunk_set'
      AND j.worker_id=worker AND j.claim_token=token FOR UPDATE;
    IF NOT FOUND THEN RETURN 'stale'; END IF;
    IF item.status='succeeded' AND EXISTS (
        SELECT 1 FROM veridex.embedding_sets e WHERE e.job_id=job AND e.id=artifact AND e.sha256=fingerprint
          AND e.manifest=body AND e.vectors=packed
    ) THEN RETURN 'succeeded'; END IF;
    IF item.status<>'running' OR item.lease_expires_at<=clock_timestamp() THEN RETURN 'stale'; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(item.document_id::text,49315));
    SELECT * INTO source FROM veridex.embedding_source(item);
    IF NOT FOUND OR NOT veridex.job_eligible(item) THEN RETURN 'stale'; END IF;
    IF source.digest<>encode(sha256(convert_to(source.payload,'UTF8')),'hex')
       OR body IS NULL OR octet_length(body)>8388608 OR packed IS NULL
       OR octet_length(packed)>33554432 OR fingerprint IS NULL
       OR fingerprint<>encode(sha256(convert_to(body,'UTF8') || packed),'hex')
       THEN RETURN 'invalid'; END IF;
    data := body::jsonb;
    input_chunks := source.payload::jsonb->'chunks';
    dimensions := (source.configuration::jsonb->>'dimensions')::integer;
    IF dimensions IS NULL OR dimensions NOT IN (1536,3072) THEN RETURN 'invalid'; END IF;
    vector_bytes := dimensions * 4;
    IF data->>'schema_version' IS DISTINCT FROM '1'
       OR data->>'id' IS DISTINCT FROM artifact::text
       OR data->>'corpus_id' IS DISTINCT FROM item.corpus_id::text
       OR data->>'document_id' IS DISTINCT FROM item.document_id::text
       OR data->>'version_id' IS DISTINCT FROM item.version_id::text
       OR data->>'asset_id' IS DISTINCT FROM item.asset_id::text
       OR data->>'publication_id' IS DISTINCT FROM source.publication_id::text
       OR data->>'chunk_set_id' IS DISTINCT FROM source.chunk_id::text
       OR data->>'chunk_set_sha256' IS DISTINCT FROM source.digest
       OR data->>'configuration_sha256' IS DISTINCT FROM source.configuration_sha256
       OR data->>'vector_payload_sha256' IS DISTINCT FROM encode(sha256(packed),'hex')
       OR data#>>'{model,provider}' IS DISTINCT FROM 'fake'
       OR data#>>'{model,requested}' IS DISTINCT FROM 'fake-v1'
       OR data#>>'{model,observed}' IS DISTINCT FROM 'fake-v1'
       OR data#>>'{model,dimensions}' IS DISTINCT FROM dimensions::text
       OR data#>>'{model,tokenizer}' IS DISTINCT FROM 'cl100k_base'
       OR jsonb_typeof(data->'chunks') IS DISTINCT FROM 'array'
       OR jsonb_typeof(input_chunks) IS DISTINCT FROM 'array'
       OR jsonb_array_length(data->'chunks')=0
       OR jsonb_array_length(data->'chunks')<>jsonb_array_length(input_chunks)
       OR octet_length(packed)<>jsonb_array_length(input_chunks)*vector_bytes
       THEN RETURN 'invalid'; END IF;
    IF EXISTS (
        SELECT 1 FROM jsonb_array_elements(data->'chunks') WITH ORDINALITY output(record,idx)
        JOIN jsonb_array_elements(input_chunks) WITH ORDINALITY input(record,idx) USING (idx)
        WHERE output.record->>'chunk_id' IS DISTINCT FROM input.record->>'id'
           OR output.record->>'ordinal' IS DISTINCT FROM (idx-1)::text
           OR output.record->>'input_tokens' IS DISTINCT FROM input.record->>'tokens'
           OR output.record->>'input_sha256' IS DISTINCT FROM encode(sha256(convert_to(input.record->>'text','UTF8')),'hex')
           OR output.record->>'dimensions' IS DISTINCT FROM dimensions::text
           OR output.record->>'offset' IS DISTINCT FROM ((idx-1)*vector_bytes)::text
           OR output.record->>'vector_sha256' IS DISTINCT FROM
              encode(sha256(substring(packed,((idx-1)*vector_bytes+1)::integer,vector_bytes)),'hex')
    ) THEN RETURN 'invalid'; END IF;
    INSERT INTO veridex.embedding_sets VALUES
        (artifact,job,source.chunk_id,source.configuration_sha256,fingerprint,body,packed);
    UPDATE veridex.processing_jobs SET status='succeeded',lease_expires_at=NULL,
        completed_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE id=job AND lease_expires_at>clock_timestamp() AND veridex.job_eligible(item);
    IF NOT FOUND THEN RAISE EXCEPTION 'embedding lease or authorization lost'; END IF;
    RETURN 'succeeded';
END
$$;
CREATE FUNCTION veridex.claim_embedding(worker uuid, lease_seconds integer)
RETURNS TABLE (job_id uuid, token uuid, attempt integer, trace uuid)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    WITH candidate AS (
        SELECT j.id FROM veridex.processing_jobs j WHERE j.stage='embed_chunk_set'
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
              OR (j.stage='embed_chunk_set' AND c.execution_scope='local_fake_embeddings'
                  AND c.configuration_revision='m7-v1' AND EXISTS (SELECT 1 FROM veridex.embedding_source(j)))
          )
          AND corpus.storage_mode='local' AND a.rights->>'storage'='local'
          AND a.sha256=j.sha256 AND a.byte_size>0 AND a.status='quarantined'
          AND v.id=j.version_id AND d.id=j.document_id AND corpus.id=j.corpus_id
    )
$$;
GRANT veridex_job_ops TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_job_ops;
ALTER FUNCTION veridex.claim_embedding(uuid,integer) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.embedding_input(uuid,uuid,uuid) OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.commit_embeddings(uuid,uuid,uuid,uuid,text,text,bytea) OWNER TO veridex_job_ops;
REVOKE CREATE ON SCHEMA veridex FROM veridex_job_ops;
REVOKE veridex_job_ops FROM CURRENT_USER;
REVOKE ALL ON FUNCTION veridex.claim_embedding(uuid,integer),veridex.embedding_input(uuid,uuid,uuid),
    veridex.commit_embeddings(uuid,uuid,uuid,uuid,text,text,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.claim_embedding(uuid,integer),veridex.embedding_input(uuid,uuid,uuid),
    veridex.commit_embeddings(uuid,uuid,uuid,uuid,text,text,bytea) TO veridex_worker;
COMMIT;
