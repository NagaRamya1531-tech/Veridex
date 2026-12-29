BEGIN;
-- This predicate releases no payload. The outer query must also pass app RLS.
CREATE FUNCTION veridex.archive_approved(target uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM veridex.canonical_publications p
        JOIN veridex.canonical_artifacts a ON a.id=p.artifact_id AND a.document_id=p.document_id
        JOIN veridex.canonical_approvals g ON g.id=p.approval_id AND g.artifact_id=a.id
        JOIN veridex.processing_jobs j ON j.id=p.job_id AND j.version_id=a.version_id
        JOIN veridex.processing_jobs n ON n.id=a.job_id AND n.asset_id=j.asset_id
        JOIN veridex.extraction_artifacts x ON x.id=a.extraction_id AND x.asset_id=j.asset_id
        JOIN veridex.processing_jobs e ON e.id=x.job_id AND e.asset_id=j.asset_id
        WHERE p.id=target AND g.actor_id=veridex.actor() AND g.revoked_at IS NULL
          AND g.artifact_sha256=a.sha256 AND g.previous_publication IS NOT DISTINCT FROM p.previous_publication
          AND veridex.canonical_approver(p.document_id,g.actor_id)
          AND j.document_id=p.document_id AND j.stage='publish_document'
          AND n.stage='normalize_document' AND e.stage='extract_document'
          AND j.status='succeeded' AND n.status='succeeded' AND e.status='succeeded'
          AND veridex.job_eligible(j) AND veridex.job_eligible(n) AND veridex.job_eligible(e)
          AND (current_setting('veridex.production',true) IS DISTINCT FROM 'on'
               OR EXISTS (SELECT 1 FROM veridex.cloud_synthetic_assets c WHERE c.asset_id=j.asset_id
                          AND c.sha256=j.sha256 AND c.revoked_at IS NULL))
    )
$$;
GRANT veridex_job_ops TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_job_ops;
ALTER FUNCTION veridex.archive_approved(uuid) OWNER TO veridex_job_ops;
REVOKE CREATE ON SCHEMA veridex FROM veridex_job_ops;
SET LOCAL ROLE veridex_job_ops;
REVOKE ALL ON FUNCTION veridex.archive_approved(uuid) FROM PUBLIC,veridex_worker,veridex_app;
GRANT EXECUTE ON FUNCTION veridex.archive_approved(uuid) TO veridex_app;
RESET ROLE;
REVOKE veridex_job_ops FROM CURRENT_USER;
COMMIT;
