from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.enums import (
    ProvisioningErrorCode,
    RepositoryProvisioningState,
    RepositoryRole,
    RepositoryVisibility,
)

REPO_SLUG_MIN_LENGTH = 2
REPO_SLUG_MAX_LENGTH = 39
REPO_DISPLAY_NAME_MAX_LENGTH = 64
REPO_DESCRIPTION_MAX_LENGTH = 280


class RepositoryCreateRequest(BaseModel):
    slug: str = Field(min_length=REPO_SLUG_MIN_LENGTH, max_length=REPO_SLUG_MAX_LENGTH)
    display_name: str = Field(min_length=1, max_length=REPO_DISPLAY_NAME_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=REPO_DESCRIPTION_MAX_LENGTH)
    visibility: RepositoryVisibility = RepositoryVisibility.PRIVATE


class RepositoryUpdateRequest(BaseModel):
    slug: str | None = Field(
        default=None, min_length=REPO_SLUG_MIN_LENGTH, max_length=REPO_SLUG_MAX_LENGTH
    )
    display_name: str | None = Field(
        default=None, min_length=1, max_length=REPO_DISPLAY_NAME_MAX_LENGTH
    )
    description: str | None = Field(default=None, max_length=REPO_DESCRIPTION_MAX_LENGTH)
    visibility: RepositoryVisibility | None = None
    archived: bool | None = None


class RepositoryPermissionRequest(BaseModel):
    user: str = Field(min_length=1, max_length=320)
    role: RepositoryRole


class RepositoryPermissionResponse(BaseModel):
    id: UUID
    repository_id: UUID
    user_id: UUID
    role: RepositoryRole
    granted_by_user_id: UUID
    created_at: datetime
    updated_at: datetime
    user_email: str
    user_display_name: str


class RepositorySummary(BaseModel):
    id: UUID
    organization_id: UUID
    slug: str
    display_name: str
    description: str | None
    visibility: RepositoryVisibility
    created_by_user_id: UUID
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    provisioning_state: RepositoryProvisioningState
    provisioned_at: datetime | None
    is_browsable: bool
    viewer_role: RepositoryRole | None
    can_manage: bool
    inherited_access: bool


class RepositoryDetailResponse(RepositorySummary):
    organization_slug: str
    organization_is_personal: bool = False
    phase_status: str
    # Enum code only; never stderr, paths or exception text (I36).
    provisioning_error: ProvisioningErrorCode | None = None
    provisioning_started_at: datetime | None = None


class RepositoryProvisionResponse(BaseModel):
    id: UUID
    slug: str
    organization_slug: str
    provisioning_state: RepositoryProvisioningState
    provisioned_at: datetime | None
    is_browsable: bool


class ChangesetSummaryResponse(BaseModel):
    node: str
    short_node: str
    parents: list[str]
    author_name: str
    author_email_when_available: str | None
    timestamp: datetime
    message: str
    branch: str
    files_changed_count_when_available: int | None
    insertions_when_available: int | None = None
    deletions_when_available: int | None = None
    # Phase 2 (additive).
    tags: list[str] = []
    bookmarks: list[str] = []
    is_branch_head: bool = False
    is_merge: bool = False
    has_binary: bool = False
    stats_too_large: bool = False


class ChangesetListResponse(BaseModel):
    changesets: list[ChangesetSummaryResponse]
    next_cursor: str | None
    scan_truncated: bool = False


class ChangesetDetailResponse(BaseModel):
    node: str
    short_node: str
    parents: list[str]
    author_name: str
    author_email_when_available: str | None
    timestamp: datetime
    message: str
    branch: str
    tags: list[str]
    bookmarks: list[str]
    files_changed: list[str]
    files_changed_count_when_available: int | None = None
    insertions_when_available: int | None = None
    deletions_when_available: int | None = None
    changed_files: list[ChangesetChangedFileResponse] = []
    is_merge: bool = False
    has_binary: bool = False
    stats_too_large: bool = False


class ChangesetChangedFileResponse(BaseModel):
    path: str
    status: str
    insertions: int | None = None
    deletions: int | None = None
    old_path: str | None = None
    binary: bool = False
    old_mode: str | None = None
    new_mode: str | None = None


class DiffLineResponse(BaseModel):
    kind: Literal["context", "add", "del", "meta"]
    old_line: int | None
    new_line: int | None
    text: str
    # Cut at 2000 characters for display; insertion/deletion counts are unaffected.
    truncated: bool = False


class DiffHunkResponse(BaseModel):
    header: str
    old_start: int
    old_lines: int
    new_start: int
    new_lines: int
    lines: list[DiffLineResponse]


class DiffFileResponse(BaseModel):
    path: str
    old_path: str | None
    status: Literal["added", "modified", "removed", "renamed", "copied"]
    binary: bool
    old_mode: str | None
    new_mode: str | None
    insertions: int
    deletions: int
    too_large: bool
    truncated: bool
    long_lines_truncated: bool = False
    hunks: list[DiffHunkResponse]


class ChangesetDiffResponse(BaseModel):
    content: str
    is_truncated: bool
    truncation_reason_when_applicable: str | None = None
    files: list[DiffFileResponse] = []
    files_truncated: bool = False


class TreeEntryChangesetResponse(BaseModel):
    node: str
    short_node: str
    summary: str
    author_name: str
    date: datetime


class RepositoryTreeEntryResponse(BaseModel):
    name: str
    path: str
    kind: str
    size: int | None = None
    # Null past the per-directory file cap (REVFORGE_TREE_LAST_CHANGESET_FILE_CAP).
    last_changeset: TreeEntryChangesetResponse | None = None


class RepositoryDirectoryBrowseResponse(BaseModel):
    kind: str = "directory"
    revision: str
    path: str
    entries: list[RepositoryTreeEntryResponse]


class RepositoryFileBrowseResponse(BaseModel):
    kind: str = "file"
    revision: str
    path: str
    content: str | None = None
    language_hint_when_available: str | None = None
    is_binary: bool
    is_too_large: bool
    size_when_known: int | None = None
    content_kind: Literal["text", "binary", "image", "font", "symlink"] = "text"
    size: int | None = None
    language: str | None = None


class RepositoryBlameLineResponse(BaseModel):
    line_number: int
    origin_line: int | None = None
    node: str
    short_node: str
    author_name: str
    author_email: str | None = None
    date: datetime | None = None
    summary: str = ""
    path: str
    content: str
    # Pre-Phase-1 field names, kept for the frozen React app until cutover.
    revision: str
    short_revision: str
    author_email_when_available: str | None


class RepositoryBlameResponse(BaseModel):
    revision: str
    path: str
    is_binary: bool = False
    is_too_large: bool = False
    lines: list[RepositoryBlameLineResponse]


class RepositoryLanguageShareResponse(BaseModel):
    name: str
    percent: float
    color: str


class RepositoryStatsResponse(BaseModel):
    languages: list[RepositoryLanguageShareResponse]
    contributors: int
    contributors_truncated: bool
    size_bytes: int


class CodeSearchMatchResponse(BaseModel):
    path: str
    line: int
    text: str
    ranges: list[tuple[int, int]]


class CodeSearchResponse(BaseModel):
    items: list[CodeSearchMatchResponse]
    truncated: bool


class RepositoryFileSearchMatchResponse(BaseModel):
    path: str
    language_hint_when_available: str | None = None


class RepositoryFileSearchResponse(BaseModel):
    revision: str
    query: str
    results: list[RepositoryFileSearchMatchResponse]


class RepositoryRefResponse(BaseModel):
    name: str
    node: str
    short_node: str
    updated_at: datetime | None = None
    summary: str | None = None
    # Branches only: open | closed | merged.
    state: Literal["open", "closed", "merged"] | None = None


class RepositoryRefsResponse(BaseModel):
    branches: list[RepositoryRefResponse]
    tags: list[RepositoryRefResponse]
    bookmarks: list[RepositoryRefResponse]


class RepositoryTransportInfo(BaseModel):
    organization_slug: str
    repository_slug: str
    provisioning_state: RepositoryProvisioningState
    is_browsable: bool
    viewer_role: RepositoryRole | None
    can_read: bool
    can_write: bool


class RepositoryHttpsTransportResponse(BaseModel):
    enabled: bool
    clone_url: str
    clone_command: str
    username_hint: str | None
    password_hint: str | None


class RepositorySshTransportResponse(BaseModel):
    enabled: bool
    clone_url: str
    clone_command: str
    username: str
    port: int | None
    authorized_keys_path_hint: str | None


class RepositoryTransportSetupResponse(BaseModel):
    has_active_token: bool
    has_active_ssh_key: bool
    recommended_next_step: str


class RepositoryTransportResponse(BaseModel):
    repository: RepositoryTransportInfo
    https: RepositoryHttpsTransportResponse
    # Null for anonymous viewers of public repositories (HTTPS anonymous clone only).
    ssh: RepositorySshTransportResponse | None
    setup: RepositoryTransportSetupResponse


class TransportSettingsUpdateRequest(BaseModel):
    """Toggle per-repo transport settings.

    TODO: requires a migration when transport config is stored per-repo.
    Currently accepts the payload, validates it, and returns the current
    transport metadata unchanged (config-derived, not per-repo).
    """

    ssh: bool | None = None
    https: bool | None = None
    anonymous_clone: bool | None = None
