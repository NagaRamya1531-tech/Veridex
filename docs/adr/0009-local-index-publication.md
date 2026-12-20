# 0009 · Local index publication

M5 already activates approved canonical documents before embedding. Preserve that
contract and add a separate search pointer. A new canonical publication hides the
previous index immediately. This accepts a temporary gap to prevent stale results.
Never change canonical history to roll back an index failure.

Use the official disk-backed Qdrant local engine in a single trusted process.
One collection per immutable embedding set isolates builds and makes missing,
extra and orphan points detectable. Shared collections scale better but need
generation filters and more complex cleanup. Store dot-product float32 and
hashed term frequencies together to preserve exact bytes and point alignment.
Ranking, BM25 weighting and corpus statistics belong to M9.

Require a separate local grant bound to the embedding checksum. The trusted
operator serializes writes and cleanup. Readers use PostgreSQL document RLS
and current eligibility before and after filtered access. An interrupted build
has no visibility until verified. Rebuild from private artifacts after loss.

Cleanup requires exclusive use of an idle PostgreSQL connection. A savepoint
can expose an uncommitted replacement to cleanup and leave the original
pointer without its collection after rollback. Commit inactive pointer
removals first. Reacquire the same writer lock and read all committed
pointers again before deleting collections, since publication can occur
between transactions. A crash between phases leaves orphans for the next run.

Recheck source eligibility at batch boundaries so revocation stops further
work without holding a grant lock across Qdrant I/O. A batch already in flight
can finish. Reconcile its unpublished points after failure. At pointer write,
an AFTER row trigger locks the matching active grant FOR SHARE and rechecks
the source. A revocation committed first aborts the replacement, preserving
the previous pointer. If publication locks first, revocation waits for the
transaction and subsequently hides the index. A foreign key alone protects
the key but permits updates to revoked_at. The trigger owner has the column
privilege needed for locking and an RLS check denying actual updates.
