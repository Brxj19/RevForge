from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import ensure_utc
from app.domain.enums import RepositoryVisibility
from app.models.audit_event import AuditEvent
from app.models.repository import Repository
from app.models.repository_event import RepositoryEvent

CONTRIBUTION_EVENT_TYPES = (
    "organization.created",
    "repository.archived",
    "repository.created",
    "repository.permission_granted",
    "repository.permission_revoked",
    "repository.push.accepted",
    "repository.slug_renamed",
    "repository.unarchived",
    "repository.updated",
)
LAST_YEAR_RANGE_DAYS = 365


@dataclass(slots=True)
class ContributionActivity:
    total: int
    start_date: date
    end_date: date
    daily_counts: list[tuple[date, int]]


def push_changeset_count(payload: object) -> int:
    """Return the number of changesets represented by a push payload."""
    if not isinstance(payload, dict):
        return 1
    raw_count = payload.get("pushed_count")
    if isinstance(raw_count, int) and not isinstance(raw_count, bool) and raw_count >= 0:
        return raw_count
    raw_nodes = payload.get("pushed_nodes")
    if isinstance(raw_nodes, list) and len(raw_nodes) > 0:
        return len(raw_nodes)
    return 1


async def list_user_contribution_activity(
    session: AsyncSession,
    *,
    user_id: UUID,
    end_date: date | None = None,
    range_days: int = LAST_YEAR_RANGE_DAYS,
    public_only: bool = False,
) -> ContributionActivity:
    resolved_end_date = end_date or datetime.now(UTC).date()
    start_date = resolved_end_date - timedelta(days=range_days - 1)
    start_at = datetime.combine(start_date, time.min, tzinfo=UTC)
    end_at = datetime.combine(resolved_end_date + timedelta(days=1), time.min, tzinfo=UTC)

    counts_by_date: dict[date, int] = defaultdict(int)

    # 1. Count pushed changesets from RepositoryEvent (authoritative push record).
    push_stmt = select(
        RepositoryEvent.occurred_at,
        RepositoryEvent.payload_json,
    ).where(
        RepositoryEvent.actor_user_id == user_id,
        RepositoryEvent.event_type == "repository.push.accepted",
        RepositoryEvent.occurred_at >= start_at,
        RepositoryEvent.occurred_at < end_at,
    )
    if public_only:
        push_stmt = push_stmt.join(
            Repository, RepositoryEvent.repository_id == Repository.id
        ).where(Repository.visibility == RepositoryVisibility.PUBLIC)

    push_result = await session.execute(push_stmt)
    for occurred_at, payload_json in push_result.all():
        event_date = ensure_utc(occurred_at).date()
        counts_by_date[event_date] += push_changeset_count(payload_json)

    # 2. Count control-plane contribution audit events (skipping push audit events
    #    linked to a RepositoryEvent so pushes are never double-counted).
    audit_stmt = select(
        AuditEvent.event_type,
        AuditEvent.created_at,
        AuditEvent.metadata_json,
    ).where(
        AuditEvent.actor_user_id == user_id,
        AuditEvent.event_type.in_(CONTRIBUTION_EVENT_TYPES),
        AuditEvent.created_at >= start_at,
        AuditEvent.created_at < end_at,
    )
    if public_only:
        audit_stmt = audit_stmt.join(
            Repository, AuditEvent.repository_id == Repository.id, isouter=True
        ).where(
            (AuditEvent.repository_id.is_(None))
            | (Repository.visibility == RepositoryVisibility.PUBLIC)
        )

    audit_result = await session.execute(audit_stmt)
    for event_type, created_at, metadata_json in audit_result.all():
        if event_type == "repository.push.accepted" and isinstance(metadata_json, dict):
            if metadata_json.get("repository_event_id"):
                continue
            increment = push_changeset_count(metadata_json)
        else:
            increment = 1
        event_date = ensure_utc(created_at).date()
        counts_by_date[event_date] += increment

    daily_counts = []
    for offset in range(range_days):
        current_date = start_date + timedelta(days=offset)
        daily_counts.append((current_date, counts_by_date.get(current_date, 0)))

    return ContributionActivity(
        total=sum(count for _, count in daily_counts),
        start_date=start_date,
        end_date=resolved_end_date,
        daily_counts=daily_counts,
    )
