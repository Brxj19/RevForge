from __future__ import annotations

from pydantic import BaseModel


class UserSearchResult(BaseModel):
    user_id: str
    display_name: str
    handle: str
    email: str | None = None
    eligible: bool = True
    status: str = ""
    label: str = ""


class UserSearchResponse(BaseModel):
    items: list[UserSearchResult]


class PublicUserOrgResponse(BaseModel):
    slug: str
    display_name: str


class PublicUserRepoResponse(BaseModel):
    org_slug: str
    repo_slug: str
    display_name: str
    description: str | None = None
    language: str | None = None
    language_color: str | None = None
    activity: list[int] = []


class PublicUserResponse(BaseModel):
    handle: str
    display_name: str
    email: str | None = None
    organizations: list[PublicUserOrgResponse] = []
    public_repos: list[PublicUserRepoResponse] = []
    is_own_profile: bool = False
