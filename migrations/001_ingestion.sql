BEGIN;
CREATE SCHEMA veridex;
REVOKE ALL ON SCHEMA veridex FROM PUBLIC;
CREATE ROLE veridex_app NOLOGIN NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA veridex TO veridex_app;

CREATE FUNCTION veridex.actor() RETURNS uuid
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = pg_catalog
AS $$ SELECT nullif(current_setting('veridex.actor', true), '')::uuid $$;

CREATE TABLE veridex.corpora (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    storage_mode text NOT NULL CHECK (storage_mode IN ('local', 'managed'))
);
CREATE TABLE veridex.corpus_grants (
    corpus_id uuid NOT NULL REFERENCES veridex.corpora,
    actor_id uuid NOT NULL,
    can_create boolean NOT NULL DEFAULT false,
    PRIMARY KEY (corpus_id, actor_id)
);
CREATE TABLE veridex.documents (
    id uuid PRIMARY KEY,
    corpus_id uuid NOT NULL REFERENCES veridex.corpora,
    owner_id uuid NOT NULL,
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE veridex.document_grants (
    document_id uuid NOT NULL REFERENCES veridex.documents,
    actor_id uuid NOT NULL,
    can_revise boolean NOT NULL DEFAULT false,
    PRIMARY KEY (document_id, actor_id)
);
CREATE TABLE veridex.document_versions (
    id uuid PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES veridex.documents,
    ordinal integer NOT NULL CHECK (ordinal > 0),
    predecessor_id uuid,
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, id),
    UNIQUE (document_id, ordinal),
    FOREIGN KEY (document_id, predecessor_id) REFERENCES veridex.document_versions (document_id, id),
    CHECK ((ordinal = 1) = (predecessor_id IS NULL))
);
CREATE TABLE veridex.file_assets (
    id uuid PRIMARY KEY,
    version_id uuid NOT NULL UNIQUE REFERENCES veridex.document_versions,
    object_key uuid NOT NULL UNIQUE,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    byte_size bigint NOT NULL CHECK (byte_size > 0),
    media_type text NOT NULL,
    display_name text NOT NULL,
    metadata jsonb NOT NULL,
    rights jsonb NOT NULL,
    status text NOT NULL DEFAULT 'quarantined' CHECK (status = 'quarantined')
);
CREATE TABLE veridex.upload_approvals (
    corpus_id uuid NOT NULL REFERENCES veridex.corpora,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    destination text NOT NULL,
    evidence text NOT NULL CHECK (length(evidence) > 0),
    PRIMARY KEY (corpus_id, sha256, destination)
);
CREATE TABLE veridex.ingestion_requests (
    actor_id uuid NOT NULL,
    scope text NOT NULL,
    key text NOT NULL,
    fingerprint text NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{64}$'),
    object_key uuid NOT NULL UNIQUE,
    destination text NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'committed', 'retired')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    result jsonb,
    PRIMARY KEY (actor_id, scope, key),
    CHECK ((state = 'committed') = (result IS NOT NULL))
);
CREATE INDEX corpus_grants_actor ON veridex.corpus_grants (actor_id, corpus_id);
CREATE INDEX document_grants_actor ON veridex.document_grants (actor_id, document_id);
CREATE INDEX documents_corpus ON veridex.documents (corpus_id);
CREATE INDEX pending_uploads ON veridex.ingestion_requests (actor_id, updated_at) WHERE state = 'pending';

ALTER TABLE veridex.corpora ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.corpus_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.document_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.document_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.file_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.upload_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE veridex.ingestion_requests ENABLE ROW LEVEL SECURITY;

CREATE POLICY own_corpus_grants ON veridex.corpus_grants FOR SELECT TO veridex_app
    USING (actor_id = veridex.actor());
CREATE POLICY own_document_grants ON veridex.document_grants FOR SELECT TO veridex_app
    USING (actor_id = veridex.actor());
CREATE POLICY member_corpora ON veridex.corpora FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.corpus_grants g WHERE g.corpus_id = corpora.id));
CREATE POLICY visible_documents ON veridex.documents FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.corpora c WHERE c.id = corpus_id)
        AND (owner_id = veridex.actor()
        OR EXISTS (SELECT 1 FROM veridex.document_grants g WHERE g.document_id = documents.id)));
CREATE POLICY create_documents ON veridex.documents FOR INSERT TO veridex_app
    WITH CHECK (owner_id = veridex.actor() AND EXISTS (
        SELECT 1 FROM veridex.corpus_grants g WHERE g.corpus_id = documents.corpus_id AND can_create));
CREATE POLICY visible_versions ON veridex.document_versions FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.documents d WHERE d.id = document_id));
CREATE POLICY add_versions ON veridex.document_versions FOR INSERT TO veridex_app
    WITH CHECK (created_by = veridex.actor() AND EXISTS (
        SELECT 1 FROM veridex.documents d WHERE d.id = document_versions.document_id
        AND (d.owner_id = veridex.actor() OR EXISTS (
            SELECT 1 FROM veridex.document_grants g WHERE g.document_id = d.id AND can_revise))));
CREATE POLICY visible_assets ON veridex.file_assets FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.document_versions v WHERE v.id = version_id));
CREATE POLICY add_assets ON veridex.file_assets FOR INSERT TO veridex_app
    WITH CHECK (EXISTS (SELECT 1 FROM veridex.document_versions v
        WHERE v.id = version_id AND v.created_by = veridex.actor()));
CREATE POLICY visible_approvals ON veridex.upload_approvals FOR SELECT TO veridex_app
    USING (EXISTS (SELECT 1 FROM veridex.corpora c WHERE c.id = corpus_id));
CREATE POLICY own_requests ON veridex.ingestion_requests TO veridex_app
    USING (actor_id = veridex.actor()) WITH CHECK (actor_id = veridex.actor());

GRANT SELECT ON ALL TABLES IN SCHEMA veridex TO veridex_app;
GRANT INSERT ON veridex.documents, veridex.document_versions, veridex.file_assets,
    veridex.ingestion_requests TO veridex_app;
GRANT UPDATE (state, result, updated_at) ON veridex.ingestion_requests TO veridex_app;
COMMIT;
