BEGIN;
-- Same invoker identity and visibility checks as index_live. Expose no vectors.
CREATE FUNCTION veridex.context_source(doc uuid, target uuid)
RETURNS TABLE (payload text, digest text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT s.payload,s.manifest::jsonb->>'chunk_set_sha256'
    FROM veridex.index_source(target) s
    JOIN veridex.index_publications i ON i.document_id=s.document_id
    JOIN veridex.documents d ON d.id=i.document_id
    WHERE i.document_id=doc AND i.embedding_id=target
$$;
GRANT veridex_indexer TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_indexer;
ALTER FUNCTION veridex.context_source(uuid,uuid) OWNER TO veridex_indexer;
REVOKE CREATE ON SCHEMA veridex FROM veridex_indexer;
REVOKE veridex_indexer FROM CURRENT_USER;
REVOKE ALL ON FUNCTION veridex.context_source(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.context_source(uuid,uuid) TO veridex_app;
COMMIT;
