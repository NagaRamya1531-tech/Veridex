BEGIN;
-- Bound the same currently eligible, actor-visible source data returned by
-- index_publications + context_source. Avoid evaluating index_source once
-- in index_visible and then again in context_source for each publication.
-- The owner has NOBYPASSRLS; document and corpus grants remain enforced by
-- its existing index_document/index_membership/index_access policies. The
-- existing index_source predicate still validates the full publication chain.
CREATE FUNCTION veridex.batch_context_scope(target_corpus uuid)
RETURNS TABLE (
    document_id uuid, embedding_id uuid, point_count integer,
    ids_sha256 text, checksum text, publication_id uuid, version_id uuid,
    payload text, digest text
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    WITH eligible AS MATERIALIZED (
        SELECT i.document_id,i.embedding_id,i.point_count,i.ids_sha256,i.checksum,
               s.publication_id,s.version_id,s.payload,
               s.manifest::jsonb->>'chunk_set_sha256' AS digest
        FROM veridex.index_publications i
        JOIN veridex.documents d ON d.id=i.document_id
        CROSS JOIN LATERAL veridex.index_source(i.embedding_id) s
        WHERE d.corpus_id=target_corpus AND s.corpus_id=target_corpus
          AND s.document_id=i.document_id AND veridex.actor() IS NOT NULL
        ORDER BY i.document_id LIMIT 101
    )
    SELECT e.document_id,e.embedding_id,e.point_count,e.ids_sha256,e.checksum,
           e.publication_id,e.version_id,
           CASE WHEN sum(octet_length(e.payload)) OVER () <= 8388608
                THEN e.payload END,e.digest
    FROM eligible e ORDER BY e.document_id
$$;
GRANT veridex_indexer TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_indexer;
ALTER FUNCTION veridex.batch_context_scope(uuid) OWNER TO veridex_indexer;
REVOKE CREATE ON SCHEMA veridex FROM veridex_indexer;
SET LOCAL ROLE veridex_indexer;
REVOKE ALL ON FUNCTION veridex.batch_context_scope(uuid) FROM PUBLIC,veridex_worker,veridex_app;
GRANT EXECUTE ON FUNCTION veridex.batch_context_scope(uuid) TO veridex_app;
RESET ROLE;
REVOKE veridex_indexer FROM CURRENT_USER;
COMMIT;
