"""Add personal organization columns and backfill personal workspaces for existing users.

Revision ID: 0018_personal_organizations
Revises: 0017_auth_verification_and_reset
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa

from alembic import op
from app.core.reserved_slugs import is_reserved_slug
from app.core.security import SLUG_RE

revision = "0018_personal_organizations"
down_revision = "0017_auth_verification_and_reset"
branch_labels = None
depends_on = None


def _format_personal_org_name(display_name: str) -> str:
    cleaned = (display_name or "").strip() or "User"
    suffix = "'s Org"
    return f"{cleaned[: 120 - len(suffix)]}{suffix}"


def _pick_unique_slug(handle: str, taken: set[str]) -> str:
    base = (handle or "user").strip().lower()[:39]
    if len(base) >= 2 and SLUG_RE.match(base) and not is_reserved_slug(base) and base not in taken:
        return base

    stem = base[:28].rstrip("-") or "user"
    candidate = f"{stem}-personal"
    counter = 2
    while candidate in taken or is_reserved_slug(candidate):
        suffix = f"-personal-{counter}"
        candidate = f"{stem[: 39 - len(suffix)].rstrip('-')}{suffix}"
        counter += 1
    return candidate


def upgrade() -> None:
    conn = op.get_bind()
    op.add_column(
        "organizations",
        sa.Column("is_personal", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "organizations",
        sa.Column("personal_owner_user_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    if conn.dialect.name != "sqlite":
        op.create_foreign_key(
            "fk_organizations_personal_owner_user_id",
            "organizations",
            "users",
            ["personal_owner_user_id"],
            ["id"],
            ondelete="CASCADE",
        )
    op.create_index(
        "ix_organizations_personal_owner_user_id",
        "organizations",
        ["personal_owner_user_id"],
        unique=True,
    )

    # Backfill personal workspaces for existing verified users.
    taken_slugs = {
        row[0] for row in conn.execute(sa.text("SELECT slug FROM organizations")).fetchall()
    }
    users = conn.execute(
        sa.text(
            "SELECT id, handle, display_name FROM users "
            "WHERE email_verified_at IS NOT NULL "
            "ORDER BY created_at ASC"
        )
    ).fetchall()

    for user_id, handle, display_name in users:
        owner_uuid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
        slug = _pick_unique_slug(handle, taken_slugs)
        taken_slugs.add(slug)
        org_id = uuid.uuid4()
        member_id = uuid.uuid4()
        conn.execute(
            sa.text(
                "INSERT INTO organizations "
                "(id, slug, display_name, description, is_personal, "
                "personal_owner_user_id, created_at, updated_at) "
                "VALUES (:id, :slug, :display_name, :description, TRUE, "
                ":owner_id, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ).bindparams(
                sa.bindparam("id", type_=sa.Uuid(as_uuid=True)),
                sa.bindparam("owner_id", type_=sa.Uuid(as_uuid=True)),
            ),
            {
                "id": org_id,
                "slug": slug,
                "display_name": _format_personal_org_name(display_name),
                "description": "Personal workspace",
                "owner_id": owner_uuid,
            },
        )
        conn.execute(
            sa.text(
                "INSERT INTO organization_members "
                "(id, organization_id, user_id, role, created_at, updated_at) "
                "VALUES (:id, :org_id, :user_id, 'owner', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ).bindparams(
                sa.bindparam("id", type_=sa.Uuid(as_uuid=True)),
                sa.bindparam("org_id", type_=sa.Uuid(as_uuid=True)),
                sa.bindparam("user_id", type_=sa.Uuid(as_uuid=True)),
            ),
            {
                "id": member_id,
                "org_id": org_id,
                "user_id": owner_uuid,
            },
        )


def downgrade() -> None:
    conn = op.get_bind()
    op.execute(sa.text("DELETE FROM organizations WHERE is_personal = TRUE"))
    op.drop_index("ix_organizations_personal_owner_user_id", table_name="organizations")
    if conn.dialect.name != "sqlite":
        op.drop_constraint(
            "fk_organizations_personal_owner_user_id",
            "organizations",
            type_="foreignkey",
        )
    op.drop_column("organizations", "personal_owner_user_id")
    op.drop_column("organizations", "is_personal")
