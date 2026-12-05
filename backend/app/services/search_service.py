"""Repository and organization search with visibility filtering."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import ensure_utc
from app.domain.enums import RepositoryVisibility
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.repository import Repository
from app.models.repository_event import RepositoryEvent
from app.models.repository_permission import RepositoryPermission
from app.models.user import User
from app.schemas.search import (
    FacetItem,
    OrgSearchHit,
    OrgSearchResponse,
    RepoSearchHit,
    RepoSearchResponse,
    SearchFacets,
)
from app.services.contribution_activity import push_changeset_count

ACTIVITY_WEEKS = 12


async def load_repository_activity(
    session: AsyncSession,
    *,
    repo_ids: list[UUID],
) -> tuple[dict[UUID, list[int]], dict[UUID, datetime]]:
    """Compute 12-week push changeset buckets and latest push timestamps per repo."""
    if not repo_ids:
        return {}, {}

    today = datetime.now(UTC).date()
    window_start_date = today - timedelta(days=ACTIVITY_WEEKS * 7 - 1)
    window_start = datetime.combine(window_start_date, time.min, tzinfo=UTC)

    buckets: dict[UUID, list[int]] = {repo_id: [0] * ACTIVITY_WEEKS for repo_id in repo_ids}
    latest_push: dict[UUID, datetime] = {}

    events_result = await session.execute(
        select(
            RepositoryEvent.repository_id,
            RepositoryEvent.occurred_at,
            RepositoryEvent.payload_json,
        ).where(
            RepositoryEvent.repository_id.in_(repo_ids),
            RepositoryEvent.event_type == "repository.push.accepted",
            RepositoryEvent.occurred_at >= window_start,
        )
    )
    for repo_id, occurred_at, payload_json in events_result.all():
        event_ts = ensure_utc(occurred_at)
        prev = latest_push.get(repo_id)
        if prev is None or event_ts > prev:
            latest_push[repo_id] = event_ts

        days_ago = (today - event_ts.date()).days
        if 0 <= days_ago < ACTIVITY_WEEKS * 7:
            bucket_index = ACTIVITY_WEEKS - 1 - (days_ago // 7)
            buckets[repo_id][bucket_index] += push_changeset_count(payload_json)

    # Also check latest push timestamp for repos with no pushes in the last 12 weeks.
    missing_latest_ids = [rid for rid in repo_ids if rid not in latest_push]
    if missing_latest_ids:
        latest_result = await session.execute(
            select(
                RepositoryEvent.repository_id,
                func.max(RepositoryEvent.occurred_at),
            )
            .where(
                RepositoryEvent.repository_id.in_(missing_latest_ids),
                RepositoryEvent.event_type == "repository.push.accepted",
            )
            .group_by(RepositoryEvent.repository_id)
        )
        for repo_id, max_occurred_at in latest_result.all():
            if max_occurred_at is not None:
                latest_push[repo_id] = ensure_utc(max_occurred_at)

    return buckets, latest_push


async def search_repositories(
    session: AsyncSession,
    *,
    actor: User | None,
    q: str | None = None,
    lang: str | None = None,
    org: str | None = None,
    visibility: str | None = None,
    sort: str | None = None,
    cursor: str | None = None,
    limit: int = 30,
) -> RepoSearchResponse:
    """Search repositories with visibility-aware filtering."""

    # Build visibility-filtered base query.
    query = select(Repository).join(Organization, Repository.organization_id == Organization.id)

    if actor is None:
        # Anonymous: public only.
        query = query.where(Repository.visibility == RepositoryVisibility.PUBLIC)
    else:
        # Signed-in: public + internal (where org member) + private (where explicit perm or admin).
        actor_orgs_subq = (
            select(OrganizationMember.organization_id).where(OrganizationMember.user_id == actor.id)
        ).scalar_subquery()

        actor_explicit_repos_subq = (
            select(RepositoryPermission.repository_id).where(
                RepositoryPermission.user_id == actor.id
            )
        ).scalar_subquery()

        # Admin org IDs: orgs where actor is owner/admin.
        admin_orgs_subq = (
            select(OrganizationMember.organization_id).where(
                OrganizationMember.user_id == actor.id,
                OrganizationMember.role.in_(["owner", "admin"]),
            )
        ).scalar_subquery()

        from sqlalchemy import or_

        query = query.where(
            or_(
                Repository.visibility == RepositoryVisibility.PUBLIC,
                # Internal: user is member of the org.
                (Repository.visibility == RepositoryVisibility.INTERNAL)
                & (Repository.organization_id.in_(actor_orgs_subq)),
                # Private: user has explicit permission.
                (Repository.visibility == RepositoryVisibility.PRIVATE)
                & (Repository.id.in_(actor_explicit_repos_subq)),
                # Private: user is org admin/owner.
                (Repository.visibility == RepositoryVisibility.PRIVATE)
                & (Repository.organization_id.in_(admin_orgs_subq)),
            )
        )

    # Exclude archived.
    query = query.where(Repository.archived_at.is_(None))

    # Text filter.
    if q:
        pattern = f"%{q}%"
        from sqlalchemy import or_

        query = query.where(
            or_(
                Repository.slug.ilike(pattern),
                Repository.display_name.ilike(pattern),
                Repository.description.ilike(pattern),
            )
        )

    # Org filter.
    if org:
        query = query.where(Organization.slug == org)

    # Visibility filter.
    if visibility:
        try:
            vis_enum = RepositoryVisibility(visibility)
            query = query.where(Repository.visibility == vis_enum)
        except ValueError:
            pass

    # Sorting — for update-time sort, incorporate latest push timestamp so the
    # SQL LIMIT selects the truly-most-recent repos across pages.
    _effective_updated = None
    if sort in (None, "updated"):
        latest_push_subq = (
            select(
                RepositoryEvent.repository_id,
                func.max(RepositoryEvent.occurred_at).label("latest_push_at"),
            )
            .where(RepositoryEvent.event_type == "repository.push.accepted")
            .group_by(RepositoryEvent.repository_id)
        ).subquery()
        query = query.outerjoin(latest_push_subq, Repository.id == latest_push_subq.c.repository_id)
        _effective_updated = case(
            (latest_push_subq.c.latest_push_at.is_(None), Repository.updated_at),
            (
                latest_push_subq.c.latest_push_at > Repository.updated_at,
                latest_push_subq.c.latest_push_at,
            ),
            else_=Repository.updated_at,
        )
        query = query.order_by(_effective_updated.desc())
    elif sort == "name":
        query = query.order_by(Repository.display_name.asc())

    # Cursor pagination.
    if cursor:
        try:
            cursor_id = UUID(cursor)
            ref_repo = await session.get(Repository, cursor_id)
            if ref_repo is not None:
                if _effective_updated is not None:
                    cursor_push_ts = await session.scalar(
                        select(func.max(RepositoryEvent.occurred_at)).where(
                            RepositoryEvent.repository_id == cursor_id,
                            RepositoryEvent.event_type == "repository.push.accepted",
                        )
                    )
                    ref_ts = ensure_utc(ref_repo.updated_at)
                    if cursor_push_ts is not None:
                        push_ts = ensure_utc(cursor_push_ts)
                        if push_ts > ref_ts:
                            ref_ts = push_ts
                    query = query.where(_effective_updated < ref_ts)
                else:
                    query = query.where(Repository.updated_at < ref_repo.updated_at)
        except ValueError:
            pass

    # Execute with limit + 1 to detect next page.
    result = await session.execute(query.limit(limit + 1))
    repos = list(result.scalars())

    next_cursor: str | None = None
    if len(repos) > limit:
        repos = repos[:limit]
        next_cursor = str(repos[-1].id)

    # Build items - need organization data and push activity.
    org_ids = {r.organization_id for r in repos}
    orgs_by_id: dict[UUID, Organization] = {}
    if org_ids:
        orgs_result = await session.execute(
            select(Organization).where(Organization.id.in_(org_ids))
        )
        orgs_by_id = {o.id: o for o in orgs_result.scalars()}

    repo_ids = [r.id for r in repos]
    activity_by_repo, latest_push_by_repo = await load_repository_activity(
        session, repo_ids=repo_ids
    )

    items: list[RepoSearchHit] = []
    for repo in repos:
        org_obj = orgs_by_id.get(repo.organization_id)
        effective_updated_at = ensure_utc(repo.updated_at)
        latest_push = latest_push_by_repo.get(repo.id)
        if latest_push is not None and latest_push > effective_updated_at:
            effective_updated_at = latest_push
        items.append(
            RepoSearchHit(
                org_slug=org_obj.slug if org_obj else "unknown",
                repo_slug=repo.slug,
                display_name=repo.display_name,
                description=repo.description,
                visibility=repo.visibility.value,
                updated_at=effective_updated_at,
                activity=activity_by_repo.get(repo.id, [0] * ACTIVITY_WEEKS),
            )
        )

    # Facets: compute over the full filtered set (without cursor/limit).
    # For performance, use separate count queries.
    facets = await _compute_facets(session, actor=actor, q=q, org=org, visibility=visibility)

    return RepoSearchResponse(
        items=items,
        facets=facets,
        next_cursor=next_cursor,
    )


async def _compute_facets(
    session: AsyncSession,
    *,
    actor: User | None,
    q: str | None,
    org: str | None,
    visibility: str | None,
) -> SearchFacets:
    """Compute facet counts for search results."""
    # Simplified facets: count by organization and visibility.
    # For performance, we limit facet computation.

    # Organization facets.
    org_query = (
        select(
            Organization.slug,
            func.count(Repository.id).label("count"),
        )
        .join(Organization, Repository.organization_id == Organization.id)
        .where(Repository.archived_at.is_(None))
    )
    if actor is None:
        org_query = org_query.where(Repository.visibility == RepositoryVisibility.PUBLIC)
    org_query = org_query.group_by(Organization.slug).order_by(func.count(Repository.id).desc())
    org_result = await session.execute(org_query.limit(20))
    org_facets = [FacetItem(value=slug, count=count) for slug, count in org_result.all()]

    # Visibility facets.
    vis_query = select(
        Repository.visibility,
        func.count(Repository.id).label("count"),
    ).where(Repository.archived_at.is_(None))
    if actor is None:
        vis_query = vis_query.where(Repository.visibility == RepositoryVisibility.PUBLIC)
    vis_query = vis_query.group_by(Repository.visibility)
    vis_result = await session.execute(vis_query)
    vis_facets = [FacetItem(value=str(vis), count=count) for vis, count in vis_result.all()]

    return SearchFacets(
        organization=org_facets,
        visibility=vis_facets,
    )


async def search_organizations(
    session: AsyncSession,
    *,
    actor: User | None,
    q: str | None = None,
) -> OrgSearchResponse:
    """Search team organizations (all for signed-in users; public-repo orgs for anonymous)."""

    query = select(Organization).where(Organization.is_personal.is_(False))

    if q:
        pattern = f"%{q}%"
        from sqlalchemy import or_

        query = query.where(
            or_(
                Organization.slug.ilike(pattern),
                Organization.display_name.ilike(pattern),
            )
        )

    if actor is None:
        # Anonymous: only orgs with at least one public repo.
        orgs_with_public = (
            select(Repository.organization_id)
            .where(Repository.visibility == RepositoryVisibility.PUBLIC)
            .distinct()
        ).scalar_subquery()
        query = query.where(Organization.id.in_(orgs_with_public))

    query = query.order_by(Organization.display_name.asc()).limit(50)
    result = await session.execute(query)
    orgs = list(result.scalars())

    # Count repos per org.
    org_ids = [o.id for o in orgs]
    counts: dict[UUID, int] = {}
    if org_ids:
        count_query = (
            select(
                Repository.organization_id,
                func.count(Repository.id),
            )
            .where(Repository.organization_id.in_(org_ids))
            .group_by(Repository.organization_id)
        )
        count_result = await session.execute(count_query)
        counts = {row[0]: row[1] for row in count_result.all()}

    return OrgSearchResponse(
        items=[
            OrgSearchHit(
                slug=org.slug,
                display_name=org.display_name,
                repo_count=counts.get(org.id, 0),
            )
            for org in orgs
        ]
    )
