"""Replay immutable history as a managed PostgreSQL 16+ non-superuser."""

from pathlib import Path

NEEDS_OWNER = {"003_extraction_artifacts", "004_canonical_publications"}
ROLE_GRANTS = {
    "002_processing_jobs": ("veridex_job_ops",),
    "003_extraction_artifacts": ("veridex_job_ops",),
    "004_canonical_publications": ("veridex_job_ops",),
    "005_chunk_sets": ("veridex_job_ops",),
    "006_embedding_sets": ("veridex_job_ops",),
    "007_index_publications": ("veridex_job_ops", "veridex_indexer"),
    "008_context": ("veridex_indexer",),
    "009_workspace": ("veridex_job_ops",),
    "011_cloud_showcase": ("veridex_job_ops", "veridex_indexer"),
    "012_batch_context_scope": ("veridex_indexer",),
    "013_archive": ("veridex_job_ops",),
}


def managed_sql(path: Path) -> str:
    sql = path.read_text()
    roles = ROLE_GRANTS.get(path.stem, ())
    if not roles:
        return sql
    if not sql.startswith("BEGIN;\n") or not sql.endswith("COMMIT;\n"):
        raise ValueError("migration transaction boundary changed")
    for role in roles:
        grant = f"GRANT {role} TO CURRENT_USER;"
        revoke = f"REVOKE {role} FROM CURRENT_USER;"
        if sql.count(grant) != 1 or sql.count(revoke) != 1:
            raise ValueError("temporary role boundary changed")
        explicit = f"GRANT {role} TO CURRENT_USER WITH INHERIT TRUE, SET TRUE;"
        # Existing functions must be replaceable before ownership is transferred.
        if path.stem in NEEDS_OWNER:
            sql = sql.replace(grant + "\n", "", 1)
            sql = sql.replace("BEGIN;\n", "BEGIN;\n" + explicit + "\n", 1)
        else:
            sql = sql.replace(grant, explicit, 1)
        # Historical grants made after relinquishing membership are ignored
        # with warnings by a managed non-superuser. Keep temporary membership
        # until the final ACL statement, inside the same transaction.
        sql = sql.replace(revoke + "\n", "", 1)
        sql = sql.removesuffix("COMMIT;\n") + revoke + "\nCOMMIT;\n"
    return sql


if __name__ == "__main__":
    for file in sorted(Path("migrations").glob("*.sql")):
        print(managed_sql(file), end="\n")
