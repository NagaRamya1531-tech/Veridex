-- Fail closed on missing/extra execute grants, not merely SQL syntax success.
WITH expected(name, worker_exec, app_exec, indexer_exec, owner) AS (
    VALUES
      ('maintain_jobs()',true,false,false,'veridex_job_ops'),
      ('claim_job(uuid,integer)',true,false,false,'veridex_job_ops'),
      ('job_dispatch(uuid,uuid,uuid)',true,false,false,'veridex_job_ops'),
      ('finish_job(uuid,uuid,uuid,text,integer)',true,false,false,'veridex_job_ops'),
      ('job_metrics()',true,false,false,'veridex_job_ops'),
      ('claim_extraction(uuid,integer)',true,false,false,'veridex_job_ops'),
      ('extraction_input(uuid,uuid,uuid)',true,false,false,'veridex_job_ops'),
      ('publish_extraction(uuid,uuid,uuid,text,text)',true,false,false,'veridex_job_ops'),
      ('canonical_claim(uuid,integer)',true,false,false,'veridex_job_ops'),
      ('canonical_input(uuid,uuid,uuid)',true,false,false,'veridex_job_ops'),
      ('commit_canonical(uuid,uuid,uuid,uuid,text,text)',true,false,false,'veridex_job_ops'),
      ('activate_canonical(uuid,uuid,uuid)',true,false,false,'veridex_job_ops'),
      ('claim_chunk(uuid,integer)',true,false,false,'veridex_job_ops'),
      ('chunk_input(uuid,uuid,uuid)',true,false,false,'veridex_job_ops'),
      ('commit_chunks(uuid,uuid,uuid,uuid,text,text)',true,false,false,'veridex_job_ops'),
      ('claim_embedding(uuid,integer)',true,false,false,'veridex_job_ops'),
      ('embedding_input(uuid,uuid,uuid)',true,false,false,'veridex_job_ops'),
      ('commit_embeddings(uuid,uuid,uuid,uuid,text,text,bytea)',true,false,false,'veridex_job_ops'),
      ('index_source(uuid)',false,false,true,'veridex_job_ops'),
      ('retry_job(uuid)',false,true,false,'veridex_job_ops'),
      ('index_live(uuid,uuid)',false,true,true,'veridex_indexer'),
      ('context_source(uuid,uuid)',false,true,true,'veridex_indexer'),
      ('cloud_dispatch(uuid,uuid,uuid)',true,false,false,'veridex_job_ops'),
      ('cloud_index_targets()',false,false,true,'veridex_job_ops'),
      ('batch_context_scope(uuid)',false,true,true,'veridex_indexer')
)
SELECT e.name AS invalid_contract
FROM expected e
LEFT JOIN pg_proc p ON p.oid=to_regprocedure('veridex.'||e.name)
WHERE p.oid IS NULL
   OR pg_get_userbyid(p.proowner)<>e.owner
   OR has_function_privilege('veridex_worker',p.oid,'EXECUTE')<>e.worker_exec
   OR has_function_privilege('veridex_app',p.oid,'EXECUTE')<>e.app_exec
   OR has_function_privilege('veridex_indexer',p.oid,'EXECUTE')<>e.indexer_exec
   OR EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
              WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
UNION ALL
SELECT p.oid::regprocedure::text
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='veridex' AND p.prosecdef
  AND EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
              WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
UNION ALL
SELECT 'retained administrator membership'
WHERE NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user)
  AND (pg_has_role(current_user,'veridex_job_ops','USAGE')
    OR pg_has_role(current_user,'veridex_indexer','USAGE')
    OR CASE WHEN current_setting('server_version_num')::integer>=160000
       THEN pg_has_role(current_user,'veridex_job_ops','SET')
         OR pg_has_role(current_user,'veridex_indexer','SET')
       ELSE pg_has_role(current_user,'veridex_job_ops','MEMBER')
         OR pg_has_role(current_user,'veridex_indexer','MEMBER') END)
ORDER BY 1;
