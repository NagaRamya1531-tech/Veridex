BEGIN;
-- Only the owner may advance a delayed transient retry. Never reset attempts,
-- change the job outcome, issue a claim or grant execution clearance.
CREATE FUNCTION veridex.retry_job(target uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    WITH advanced AS (
        UPDATE veridex.processing_jobs j
        SET available_at=statement_timestamp(), updated_at=statement_timestamp()
        FROM veridex.documents d JOIN veridex.corpus_grants g ON g.corpus_id=d.corpus_id
        WHERE j.id=target AND j.document_id=d.id AND j.corpus_id=d.corpus_id
          AND g.actor_id=veridex.actor() AND d.owner_id=g.actor_id
          AND j.status='queued' AND j.last_error_code IN ('temporary_failure','deadline_exceeded')
          AND j.attempt_count BETWEEN 1 AND j.max_attempts-1
          AND j.available_at>statement_timestamp() AND veridex.job_eligible(j)
        RETURNING j.id
    ) SELECT EXISTS(SELECT 1 FROM advanced)
$$;
GRANT veridex_job_ops TO CURRENT_USER;
GRANT CREATE ON SCHEMA veridex TO veridex_job_ops;
ALTER FUNCTION veridex.retry_job(uuid) OWNER TO veridex_job_ops;
REVOKE CREATE ON SCHEMA veridex FROM veridex_job_ops;
REVOKE veridex_job_ops FROM CURRENT_USER;
REVOKE ALL ON FUNCTION veridex.retry_job(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION veridex.retry_job(uuid) TO veridex_app;
COMMIT;
