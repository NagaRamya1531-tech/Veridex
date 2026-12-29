# Metadata isolation

RLS scopes the first query. Recheck the visible corpus, document,
ownership and edit permissions on a fresh statement at release. Return
a conflict when a listing changed and an unavailable response when a
single target is no longer visible. Permissions for job and version reads
derive from their document. This adds round trips in exchange for a
shorter stale-access window.
