from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.reserved_slugs import is_reserved_slug
from app.core.security import (
    SLUG_RE,
    normalize_optional_text,
    validate_display_name,
    validate_slug,
)
from app.domain.enums import OrganizationRole
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.repository import Repository
from app.models.repository_permission import RepositoryPermission
from app.models.user import User
from app.repositories.organizations import (
    count_owners,
    get_membership,
    get_organization_by_slug,
    get_personal_organization_for_user,
    list_members_for_organization,
    list_memberships_for_user,
)
from app.services.audit import record_audit_event
from app.services.authorization import can_manage_owner_memberships, organization_can_manage
from app.services.errors import ConflictError, ForbiddenError, NotFoundError, ValidationFailure
from app.services.user_resolution import resolve_active_user_by_identifier


async def list_organizations_for_user(
    session: AsyncSession,
    *,
    user: User,
) -> list[tuple[Organization, OrganizationMember]]:
    memberships = await list_memberships_for_user(session, user_id=user.id)
    return [(membership.organization, membership) for membership in memberships]


async def get_organization_for_user(
    session: AsyncSession,
    *,
    slug: str,
    user: User,
) -> tuple[Organization, OrganizationMember]:
    organization = await get_organization_by_slug(session, slug=validate_slug(slug))
    if organization is None:
        raise NotFoundError("Organization not found.")

    membership = await get_membership(session, organization_id=organization.id, user_id=user.id)
    if membership is None:
        raise NotFoundError("Organization not found.")
    return organization, membership


def format_personal_org_name(display_name: str) -> str:
    cleaned = display_name.strip() or "User"
    suffix = "'s Org"
    return f"{cleaned[: 120 - len(suffix)]}{suffix}"


async def _resolve_personal_org_slug(session: AsyncSession, *, base_handle: str) -> str:
    normalized = (base_handle or "user").strip().lower()[:39]
    if (
        len(normalized) >= 2
        and SLUG_RE.match(normalized)
        and not is_reserved_slug(normalized)
        and await get_organization_by_slug(session, slug=normalized) is None
        and await session.scalar(select(User.id).where(User.handle == normalized)) is None
    ):
        return normalized

    stem = normalized[:28].rstrip("-") or "user"
    candidate = f"{stem}-personal"
    counter = 2
    while (
        is_reserved_slug(candidate)
        or await get_organization_by_slug(session, slug=candidate) is not None
        or await session.scalar(select(User.id).where(User.handle == candidate)) is not None
    ):
        suffix = f"-personal-{counter}"
        candidate = f"{stem[: 39 - len(suffix)].rstrip('-')}{suffix}"
        counter += 1
    return candidate


async def ensure_personal_organization(
    session: AsyncSession,
    *,
    user: User,
    request_id: str | None = None,
    commit: bool = True,
) -> tuple[Organization, OrganizationMember]:
    """Idempotently provision a user's default personal workspace."""
    existing = await get_personal_organization_for_user(session, user_id=user.id)
    if existing is not None:
        membership = await get_membership(session, organization_id=existing.id, user_id=user.id)
        if membership is None:
            membership = OrganizationMember(
                organization_id=existing.id,
                user_id=user.id,
                role=OrganizationRole.OWNER,
            )
            session.add(membership)
            await session.flush()
            if commit:
                await session.commit()
        return existing, membership

    slug = await _resolve_personal_org_slug(session, base_handle=user.handle)
    organization = Organization(
        slug=slug,
        display_name=format_personal_org_name(user.display_name),
        description="Personal workspace",
        is_personal=True,
        personal_owner_user_id=user.id,
    )
    session.add(organization)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        existing = await get_personal_organization_for_user(session, user_id=user.id)
        if existing is not None:
            membership = await get_membership(session, organization_id=existing.id, user_id=user.id)
            if membership is None:
                membership = OrganizationMember(
                    organization_id=existing.id,
                    user_id=user.id,
                    role=OrganizationRole.OWNER,
                )
                session.add(membership)
                await session.flush()
                if commit:
                    await session.commit()
            return existing, membership
        raise

    membership = OrganizationMember(
        organization_id=organization.id,
        user_id=user.id,
        role=OrganizationRole.OWNER,
    )
    session.add(membership)
    await session.flush()

    await record_audit_event(
        session,
        event_type="organization.personal_provisioned",
        actor_user_id=user.id,
        organization_id=organization.id,
        request_id=request_id,
        metadata_json={"organization_slug": organization.slug, "is_personal": True},
    )
    if commit:
        await session.commit()
        await session.refresh(organization)
        await session.refresh(membership)
    return organization, membership


async def create_organization(
    session: AsyncSession,
    *,
    actor: User,
    slug: str,
    display_name: str,
    description: str | None,
    request_id: str | None,
) -> tuple[Organization, OrganizationMember]:
    try:
        normalized_slug = validate_slug(slug)
        normalized_name = validate_display_name(display_name)
    except ValueError as exc:
        raise ValidationFailure(str(exc)) from exc

    if is_reserved_slug(normalized_slug):
        raise ValidationFailure("This organization slug is reserved.")

    if await get_organization_by_slug(session, slug=normalized_slug) is not None:
        raise ConflictError("Organization slug is already in use.")

    existing_handle = await session.scalar(
        select(User.id).where(
            User.handle == normalized_slug,
            User.email_verified_at.is_not(None),
        )
    )
    if existing_handle is not None:
        raise ConflictError("Organization slug is already in use.")

    organization = Organization(
        slug=normalized_slug,
        display_name=normalized_name,
        description=normalize_optional_text(description),
    )
    session.add(organization)
    await session.flush()

    membership = OrganizationMember(
        organization_id=organization.id,
        user_id=actor.id,
        role=OrganizationRole.OWNER,
    )
    session.add(membership)
    await session.flush()

    await record_audit_event(
        session,
        event_type="organization.created",
        actor_user_id=actor.id,
        organization_id=organization.id,
        request_id=request_id,
        metadata_json={"organization_slug": organization.slug},
    )
    await session.commit()
    await session.refresh(organization)
    await session.refresh(membership)
    return organization, membership


async def update_organization(
    session: AsyncSession,
    *,
    organization: Organization,
    membership: OrganizationMember,
    display_name: str | None,
    description: str | None,
    actor: User,
    request_id: str | None,
) -> Organization:
    if not organization_can_manage(membership):
        raise ForbiddenError("You do not have permission to update this organization.")

    if display_name is not None:
        try:
            organization.display_name = validate_display_name(display_name)
        except ValueError as exc:
            raise ValidationFailure(str(exc)) from exc
    if description is not None:
        organization.description = normalize_optional_text(description)

    await record_audit_event(
        session,
        event_type="organization.updated",
        actor_user_id=actor.id,
        organization_id=organization.id,
        request_id=request_id,
        metadata_json={},
    )
    await session.commit()
    await session.refresh(organization)
    return organization


async def list_organization_members(
    session: AsyncSession,
    *,
    organization: Organization,
) -> list[OrganizationMember]:
    return await list_members_for_organization(session, organization_id=organization.id)


async def list_organization_members_paginated(
    session: AsyncSession,
    *,
    organization_id: UUID,
    page: int = 1,
    per_page: int = 20,
) -> tuple[list[OrganizationMember], int]:
    """Return a page of members and the total count."""
    total = int(
        await session.scalar(
            select(func.count(OrganizationMember.id)).where(
                OrganizationMember.organization_id == organization_id,
            )
        )
        or 0
    )
    offset = (page - 1) * per_page
    result = await session.execute(
        select(OrganizationMember)
        .options(selectinload(OrganizationMember.user))
        .where(OrganizationMember.organization_id == organization_id)
        .order_by(OrganizationMember.created_at.asc())
        .offset(offset)
        .limit(per_page)
    )
    return list(result.scalars()), total


async def count_organization_repositories(
    session: AsyncSession,
    *,
    organization_id: UUID,
) -> int:
    """Return the number of repositories in an organization."""
    return int(
        await session.scalar(
            select(func.count(Repository.id)).where(
                Repository.organization_id == organization_id,
            )
        )
        or 0
    )


async def add_member(
    session: AsyncSession,
    *,
    organization: Organization,
    actor_membership: OrganizationMember,
    actor: User,
    user_identifier: str,
    role: OrganizationRole,
    request_id: str | None,
) -> OrganizationMember:
    if organization.is_personal:
        raise ForbiddenError("Personal workspaces cannot have additional organization members.")
    if not organization_can_manage(actor_membership):
        raise ForbiddenError("You do not have permission to manage members.")
    if role == OrganizationRole.OWNER and not can_manage_owner_memberships(actor_membership.role):
        raise ForbiddenError("Only organization owners can assign the owner role.")

    user = await resolve_active_user_by_identifier(session, identifier=user_identifier)
    existing: OrganizationMember | None = None
    existing = await get_membership(session, organization_id=organization.id, user_id=user.id)
    if existing is not None:
        raise ConflictError("User cannot be added to this organization.")

    membership = OrganizationMember(
        organization_id=organization.id,
        user_id=user.id,
        role=role,
    )
    session.add(membership)
    await session.flush()
    await session.refresh(membership, attribute_names=["user"])

    await record_audit_event(
        session,
        event_type="organization.member_added",
        actor_user_id=actor.id,
        organization_id=organization.id,
        request_id=request_id,
        metadata_json={
            "member_user_display_name": user.display_name,
            "member_user_email": user.email,
            "role": role.value,
        },
    )
    await session.commit()
    refreshed_membership = await session.scalar(
        select(OrganizationMember)
        .options(selectinload(OrganizationMember.user))
        .where(OrganizationMember.id == membership.id)
    )
    if refreshed_membership is None:
        raise RuntimeError("Failed to reload created membership.")
    return refreshed_membership


async def update_member_role(
    session: AsyncSession,
    *,
    organization: Organization,
    actor_membership: OrganizationMember,
    actor: User,
    member_id: UUID,
    new_role: OrganizationRole,
    request_id: str | None,
) -> OrganizationMember:
    if organization.is_personal:
        raise ForbiddenError("Personal workspaces cannot have additional organization members.")
    if not organization_can_manage(actor_membership):
        raise ForbiddenError("You do not have permission to manage members.")

    membership = await session.scalar(
        select(OrganizationMember).where(
            OrganizationMember.id == member_id,
            OrganizationMember.organization_id == organization.id,
        )
    )
    if membership is None:
        raise NotFoundError("Organization member not found.")

    if membership.role == OrganizationRole.OWNER and not can_manage_owner_memberships(
        actor_membership.role
    ):
        raise ForbiddenError("Only organization owners can change owner memberships.")
    if new_role == OrganizationRole.OWNER and not can_manage_owner_memberships(
        actor_membership.role
    ):
        raise ForbiddenError("Only organization owners can assign the owner role.")

    if membership.role == OrganizationRole.OWNER and new_role != OrganizationRole.OWNER:
        owner_count = await count_owners(session, organization_id=organization.id, for_update=True)
        if owner_count <= 1:
            raise ConflictError("At least one organization owner must remain.")

    membership.role = new_role
    await session.flush()
    await session.refresh(membership, attribute_names=["user"])

    await record_audit_event(
        session,
        event_type="organization.member_role_changed",
        actor_user_id=actor.id,
        organization_id=organization.id,
        request_id=request_id,
        metadata_json={
            "member_user_display_name": membership.user.display_name,
            "member_user_email": membership.user.email,
            "role": new_role.value,
        },
    )
    await session.commit()
    reloaded_membership = await session.scalar(
        select(OrganizationMember)
        .options(selectinload(OrganizationMember.user))
        .where(OrganizationMember.id == membership.id)
    )
    if reloaded_membership is None:
        raise RuntimeError("Failed to reload updated membership.")
    return reloaded_membership


async def remove_member(
    session: AsyncSession,
    *,
    organization: Organization,
    actor_membership: OrganizationMember,
    actor: User,
    member_id: UUID,
    request_id: str | None,
) -> None:
    if organization.is_personal:
        raise ForbiddenError("The owner of a personal workspace cannot be removed.")
    if not organization_can_manage(actor_membership):
        raise ForbiddenError("You do not have permission to manage members.")

    membership = await session.scalar(
        select(OrganizationMember).where(
            OrganizationMember.id == member_id,
            OrganizationMember.organization_id == organization.id,
        )
    )
    if membership is None:
        raise NotFoundError("Organization member not found.")
    await session.refresh(membership, attribute_names=["user"])

    if membership.role == OrganizationRole.OWNER:
        if not can_manage_owner_memberships(actor_membership.role):
            raise ForbiddenError("Only organization owners can remove owner memberships.")
        owner_count = await count_owners(session, organization_id=organization.id, for_update=True)
        if owner_count <= 1:
            raise ConflictError("At least one organization owner must remain.")

    await record_audit_event(
        session,
        event_type="organization.member_removed",
        actor_user_id=actor.id,
        organization_id=organization.id,
        request_id=request_id,
        metadata_json={
            "member_user_display_name": membership.user.display_name,
            "member_user_email": membership.user.email,
        },
    )
    repository_ids = await session.scalars(
        select(Repository.id).where(Repository.organization_id == organization.id)
    )
    await session.execute(
        delete(RepositoryPermission).where(
            RepositoryPermission.user_id == membership.user_id,
            RepositoryPermission.repository_id.in_(list(repository_ids)),
        )
    )
    await session.delete(membership)
    await session.commit()
