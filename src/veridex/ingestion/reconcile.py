"""Operator command to retire a known local ingestion reservation."""

import argparse
from uuid import UUID

from psycopg import Error
from psycopg_pool import ConnectionPool

from veridex.api.settings import Settings

from .contracts import Problem
from .registry import Registry
from .storage import LocalStore


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actor", required=True, type=UUID)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument(
        "--min-age-seconds",
        type=int,
        default=900,
        choices=range(60, 86401),
        metavar="60–86400",
    )
    args = parser.parse_args()
    settings = Settings.from_env()
    if settings.mode != "local":
        parser.error("local reconciliation requires local storage mode")
    try:
        with ConnectionPool(
            settings.database_url.get_secret_value(),
            min_size=0,
            max_size=1,
            timeout=settings.network_timeout,
            kwargs={"autocommit": True},
        ) as pool:
            retired = Registry(pool).retire(
                args.actor,
                args.scope,
                args.key,
                LocalStore(settings.local_root),
                args.min_age_seconds,
            )
    except Problem as error:
        parser.exit(1, f"{error.code}\n")
    except (Error, OSError):
        parser.exit(1, "reconciliation_dependency_unavailable\n")
    print("Reservation retired" if retired else "No eligible reservation")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
