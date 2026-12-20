BEGIN;
CREATE ROLE veridex_indexer NOLOGIN NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA veridex TO veridex_indexer;

CREATE TABLE veridex.local_index_grants (
    embedding_id uuid PRIMARY KEY REFERENCES veridex.embedding_sets,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    revoked_at timestamptz
);
CREATE TABLE veridex.index_publications (
    document_id uuid PRIMARY KEY REFERENCES veridex.documents,
    embedding_id uuid UNIQUE NOT NULL REFERENCES veridex.local_index_grants,
    ids_sha256 text NOT NULL CHECK (ids_sha256 ~ '^[0-9a-f]{64}$'),
    point_count integer NOT NULL CHECK (point_count>0),
    checksum text NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$')
);
ALTER TABLE veridex.local_index_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.index_publications ENABLE ROW LEVEL SECURITY;
CREATE POLICY index_grant_read ON veridex.local_index_grants FOR SELECT TO veridex_job_ops USING (true);
GRANT SELECT ON veridex.local_index_grants TO veridex_job_ops;
CREATE POLICY index_manage ON veridex.index_publications TO veridex_indexer USING (true);
GRANT SELECT,INSERT,UPDATE,DELETE ON veridex.index_publications TO veridex_indexer;

CREATE FUNCTION veridex.index_source(target uuid)
RETURNS TABLE (document_id uuid, corpus_id uuid, version_id uuid, publication_id uuid,
               manifest text, vectors bytea, checksum text, payload text, configuration text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT j.document_id,j.corpus_id,j.version_id,s.publication_id,
           e.manifest,e.vectors,e.sha256,s.payload,s.configuration
    FROM veridex.embedding_sets e
    JOIN veridex.local_index_grants g ON g.embedding_id=e.id AND g.sha256=e.sha256
    JOIN veridex.processing_jobs j ON j.id=e.job_id
    CROSS JOIN LATERAL veridex.embedding_source(j) s
    WHERE e.id=target AND g.revoked_at IS NULL AND j.status='succeeded'
      AND e.chunk_set_id=s.chunk_id AND e.configuration_sha256=s.configuration_sha256
      AND veridex.job_eligible(j)
$$;
-- FOR SHARE needs UPDATE privilege. Reject actual writes by the function owner.
GRANT UPDATE (revoked_at) ON veridex.local_index_grants TO veridex_job_ops;
CREATE POLICY index_grant_lock ON veridex.local_index_grants FOR UPDATE TO veridex_job_ops
    USING (true) WITH CHECK (false);

CREATE FUNCTION veridex.guard_index_publication() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    PERFORM 1 FROM veridex.local_index_grants
        WHERE embedding_id=NEW.embedding_id AND revoked_at IS NULL FOR SHARE;
    IF NOT FOUND OR NOT EXISTS (
        SELECT 1 FROM veridex.index_source(NEW.embedding_id) s WHERE s.document_id=NEW.document_id
    ) THEN
        RAISE EXCEPTION 'inactive index input' USING ERRCODE='42501';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER guard_index_publication AFTER INSERT OR UPDATE ON veridex.index_publications
    FOR EACH ROW EXECUTE FUNCTION veridex.guard_index_publication();
REVOKE ALL ON FUNCTION veridex.guard_index_publication() FROM PUBLIC;

GRANT veridex_job_ops TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_job_ops;
ALTER FUNCTION veridex.guard_index_publication() OWNER TO veridex_job_ops;
ALTER FUNCTION veridex.index_source(uuid) OWNER TO veridex_job_ops;
REVOKE CREATE ON SCHEMA veridex FROM veridex_job_ops;
REVOKE veridex_job_ops FROM CURRENT_USER;
REVOKE ALL ON FUNCTION veridex.index_source(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.index_source(uuid) TO veridex_indexer;

-- Even a direct call to the visibility predicate must respect document ACLs.
GRANT SELECT (id,owner_id,corpus_id) ON veridex.documents TO veridex_indexer;
GRANT SELECT (actor_id,corpus_id) ON veridex.corpus_grants TO veridex_indexer;
GRANT SELECT (actor_id,document_id) ON veridex.document_grants TO veridex_indexer;
CREATE POLICY index_membership ON veridex.corpus_grants FOR SELECT TO veridex_indexer
    USING (actor_id=veridex.actor());
CREATE POLICY index_access ON veridex.document_grants FOR SELECT TO veridex_indexer
    USING (actor_id=veridex.actor());
CREATE POLICY index_document ON veridex.documents FOR SELECT TO veridex_indexer
    USING (EXISTS (SELECT 1 FROM veridex.corpus_grants g WHERE g.corpus_id=documents.corpus_id)
           AND (owner_id=veridex.actor() OR EXISTS
           (SELECT 1 FROM veridex.document_grants g WHERE g.document_id=documents.id)));

CREATE FUNCTION veridex.index_live(doc uuid, target uuid)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT EXISTS (SELECT 1 FROM veridex.index_source(target) s
                   JOIN veridex.index_publications i ON i.document_id=s.document_id
                   JOIN veridex.documents d ON d.id=i.document_id
                   WHERE i.document_id=doc AND i.embedding_id=target)
$$;
GRANT veridex_indexer TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_indexer;
ALTER FUNCTION veridex.index_live(uuid,uuid) OWNER TO veridex_indexer;
REVOKE CREATE ON SCHEMA veridex FROM veridex_indexer;
REVOKE veridex_indexer FROM CURRENT_USER;
REVOKE ALL ON FUNCTION veridex.index_live(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.index_live(uuid,uuid) TO veridex_app;
CREATE POLICY index_visible ON veridex.index_publications FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.documents d WHERE d.id=document_id)
           AND veridex.index_live(document_id,embedding_id));
GRANT SELECT ON veridex.index_publications TO veridex_app;
COMMIT;
