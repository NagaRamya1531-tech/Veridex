"""Replay unchanged migration history as a managed non-superuser administrator."""

from pathlib import Path

NEEDS_OWNER = {"003_extraction_artifacts", "004_canonical_publications"}
GRANT = "GRANT veridex_job_ops TO CURRENT_USER WITH INHERIT TRUE;"


def managed_sql(path: Path) -> str:
    sql = path.read_text()
    if path.stem not in NEEDS_OWNER:
        return sql
    if (
        not sql.startswith("BEGIN;\n")
        or sql.count("REVOKE veridex_job_ops FROM CURRENT_USER;") != 1
        or not sql.rstrip().endswith("COMMIT;")
    ):
        raise ValueError("historical migration transaction boundary changed")
    # PostgreSQL >=16 separates SET/MEMBER and INHERIT. The owner privileges
    # are needed for CREATE OR REPLACE, and the existing final REVOKE removes
    # the temporary inherited membership inside the same transaction.
    return sql.replace("BEGIN;\n", "BEGIN;\n" + GRANT + "\n", 1)


if __name__ == "__main__":
    for file in sorted(Path("migrations").glob("*.sql")):
        print(managed_sql(file), end="\n")
