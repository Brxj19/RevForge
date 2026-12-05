"""Phase 5 search tests.

Covers: repository search (anonymous vs signed-in, visibility filtering, text search,
org filter, sort, facets), organization search (anonymous vs signed-in).
"""

from __future__ import annotations

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}


def _register(
    client, *, email="owner@example.com", display_name="Owner", password="StrongPassword123"
):
    from tests.auth_helpers import register_and_login

    return register_and_login(client, email=email, display_name=display_name, password=password)


def _login(client, *, email="owner@example.com", password="StrongPassword123"):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def _csrf(client) -> dict[str, str]:
    token = client.cookies.get("revforge_csrf")
    assert token is not None
    return {"X-CSRF-Token": token, **ORIGIN_HEADERS}


def _create_org(client, slug="acme"):
    return client.post(
        "/api/v1/organizations",
        json={"slug": slug, "display_name": slug.title(), "description": None},
        headers=_csrf(client),
    )


def _create_repo(client, org="acme", slug="repo1", visibility="public"):
    return client.post(
        f"/api/v1/organizations/{org}/repositories",
        json={
            "slug": slug,
            "display_name": slug.replace("-", " ").title(),
            "description": f"A {visibility} repo",
            "visibility": visibility,
        },
        headers=_csrf(client),
    )


# ---------------------------------------------------------------------------
# Repository search
# ---------------------------------------------------------------------------


def test_anonymous_sees_only_public_repos(client) -> None:
    _register(client)
    _create_org(client)
    _create_repo(client, slug="pub-repo", visibility="public")
    _create_repo(client, slug="priv-repo", visibility="private")
    _create_repo(client, slug="int-repo", visibility="internal")
    client.cookies.clear()

    resp = client.get("/api/v1/search/repositories")
    assert resp.status_code == 200
    slugs = [item["repo_slug"] for item in resp.json()["items"]]
    assert "pub-repo" in slugs
    assert "priv-repo" not in slugs
    assert "int-repo" not in slugs


def test_signed_in_user_sees_public_and_internal(client) -> None:
    _register(client)
    _create_org(client)
    _create_repo(client, slug="pub-repo", visibility="public")
    _create_repo(client, slug="int-repo", visibility="internal")
    _create_repo(client, slug="priv-repo", visibility="private")

    resp = client.get("/api/v1/search/repositories")
    assert resp.status_code == 200
    slugs = [item["repo_slug"] for item in resp.json()["items"]]
    # Owner/admin of the org sees all.
    assert "pub-repo" in slugs
    assert "int-repo" in slugs
    assert "priv-repo" in slugs


def test_text_search_filters_by_name(client) -> None:
    _register(client)
    _create_org(client)
    _create_repo(client, slug="alpha-lib", visibility="public")
    _create_repo(client, slug="beta-lib", visibility="public")

    resp = client.get("/api/v1/search/repositories", params={"q": "alpha"})
    assert resp.status_code == 200
    slugs = [item["repo_slug"] for item in resp.json()["items"]]
    assert "alpha-lib" in slugs
    assert "beta-lib" not in slugs


def test_org_filter_scopes_results(client) -> None:
    _register(client)
    _create_org(client, slug="acme")
    _create_org(client, slug="widgets")
    _create_repo(client, org="acme", slug="acme-repo", visibility="public")
    _create_repo(client, org="widgets", slug="widgets-repo", visibility="public")

    resp = client.get("/api/v1/search/repositories", params={"org": "acme"})
    assert resp.status_code == 200
    slugs = [item["repo_slug"] for item in resp.json()["items"]]
    assert "acme-repo" in slugs
    assert "widgets-repo" not in slugs


def test_search_returns_facets(client) -> None:
    _register(client)
    _create_org(client)
    _create_repo(client, slug="repo-a", visibility="public")

    resp = client.get("/api/v1/search/repositories")
    assert resp.status_code == 200
    body = resp.json()
    assert "facets" in body
    assert "organization" in body["facets"]
    assert "visibility" in body["facets"]


def test_search_repos_empty_query(client) -> None:
    resp = client.get("/api/v1/search/repositories")
    assert resp.status_code == 200
    assert resp.json()["items"] == []


# ---------------------------------------------------------------------------
# Organization search
# ---------------------------------------------------------------------------


def test_anonymous_org_search_shows_orgs_with_public_repos(client) -> None:
    _register(client)
    _create_org(client, slug="visible-org")
    _create_repo(client, org="visible-org", slug="pub", visibility="public")
    _create_org(client, slug="hidden-org")
    # hidden-org has no public repos.
    client.cookies.clear()

    resp = client.get("/api/v1/search/organizations")
    assert resp.status_code == 200
    slugs = [item["slug"] for item in resp.json()["items"]]
    assert "visible-org" in slugs
    assert "hidden-org" not in slugs


def test_signed_in_org_search_shows_all(client) -> None:
    _register(client)
    _create_org(client, slug="org-a")
    _create_org(client, slug="org-b")

    resp = client.get("/api/v1/search/organizations")
    assert resp.status_code == 200
    slugs = [item["slug"] for item in resp.json()["items"]]
    assert "org-a" in slugs
    assert "org-b" in slugs


def test_org_search_text_filter(client) -> None:
    _register(client)
    _create_org(client, slug="alpha-corp")
    _create_org(client, slug="beta-inc")

    resp = client.get("/api/v1/search/organizations", params={"q": "alpha"})
    assert resp.status_code == 200
    slugs = [item["slug"] for item in resp.json()["items"]]
    assert "alpha-corp" in slugs
    assert "beta-inc" not in slugs


def test_search_repositories_includes_12_week_push_activity_and_updates_heatmap(
    client, session_factory, tmp_path
) -> None:
    import asyncio
    import json
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4

    from sqlalchemy import select

    from app.models.repository import Repository
    from app.models.user import User
    from app.services.event_spool import FileEventSpoolReader

    _register(client)
    _create_org(client, slug="impact")
    create_resp = _create_repo(client, org="impact", slug="payments-api", visibility="private")
    assert create_resp.status_code == 201

    now = datetime.now(UTC)
    two_weeks_ago = now - timedelta(days=14)
    three_days_ago = now - timedelta(days=3)

    async def _seed_and_import() -> None:
        async with session_factory() as s:
            user = await s.scalar(select(User).where(User.email == "owner@example.com"))
            repo = await s.scalar(select(Repository).where(Repository.slug == "payments-api"))
            assert user is not None and repo is not None
            repo.updated_at = three_days_ago
            await s.commit()
            repo_id = str(repo.id)
            user_id = str(user.id)

        spool = tmp_path / "spool"
        spool.mkdir()
        for ts, count in ((two_weeks_ago, 2), (now, 4)):
            (spool / f"{uuid4().hex}.json").write_text(
                json.dumps(
                    {
                        "event_type": "repository.push.accepted",
                        "repository_id": repo_id,
                        "actor_user_id": user_id,
                        "authentication_method": "http_token",
                        "pushed_nodes": ["a" * 40] * count,
                        "pushed_count": count,
                        "timestamp": ts.isoformat(),
                    }
                ),
                encoding="utf-8",
            )
        reader = FileEventSpoolReader(str(spool))
        async with session_factory() as s:
            assert await reader.import_to_db(s) == 2

    asyncio.run(_seed_and_import())

    # 1. Search repositories returns 12-week sparkline buckets and updated timestamp.
    search_resp = client.get("/api/v1/search/repositories", params={"org": "impact"})
    assert search_resp.status_code == 200
    items = search_resp.json()["items"]
    assert len(items) == 1
    hit = items[0]
    assert hit["repo_slug"] == "payments-api"
    assert len(hit["activity"]) == 12
    assert sum(hit["activity"]) == 6
    assert hit["activity"][11] == 4  # current week
    assert hit["activity"][9] == 2  # 2 weeks ago
    updated_at = datetime.fromisoformat(hit["updated_at"])
    assert updated_at >= now - timedelta(seconds=5)

    # 2. Contributions heatmap counts the exact pushed changesets without double-counting.
    contrib_resp = client.get("/api/v1/me/contributions?range=last_year")
    assert contrib_resp.status_code == 200
    days = {d["date"]: d["count"] for d in contrib_resp.json()["days"]}
    # Today has 4 pushed changesets + 2 creation events (org + repo) = 6 (no double count).
    assert days[now.date().isoformat()] == 6
    assert days[two_weeks_ago.date().isoformat()] == 2

    # 3. Activity feed shows the push once (no duplicate between AuditEvent and RepositoryEvent).
    activity_resp = client.get("/api/v1/activity", params={"category": "pushes"})
    assert activity_resp.status_code == 200
    push_items = activity_resp.json()["items"]
    assert len(push_items) == 2
    assert push_items[0]["action"] == "pushed 4 changesets to"
    assert push_items[0]["target"] == "payments-api"


def test_legacy_repository_event_updates_dashboard_without_leaking_private_pushes(
    client, session_factory
) -> None:
    import asyncio
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from app.models.repository import Repository
    from app.models.repository_event import RepositoryEvent
    from app.models.user import User

    _register(client, email="owner@example.com", display_name="Owner")
    _create_org(client, slug="secret-org")
    assert (
        _create_repo(client, org="secret-org", slug="secret-api", visibility="private").status_code
        == 201
    )

    now = datetime.now(UTC)
    three_days_ago = now - timedelta(days=3)

    async def _seed_legacy_push() -> str:
        async with session_factory() as s:
            user = await s.scalar(select(User).where(User.email == "owner@example.com"))
            repo = await s.scalar(select(Repository).where(Repository.slug == "secret-api"))
            assert user is not None and repo is not None
            repo.updated_at = three_days_ago
            s.add(
                RepositoryEvent(
                    repository_id=repo.id,
                    event_type="repository.push.accepted",
                    actor_user_id=user.id,
                    authentication_method="http_token",
                    payload_json={"pushed_nodes": ["b" * 40] * 3, "pushed_count": 3},
                    occurred_at=now,
                )
            )
            await s.commit()
            return user.handle

    owner_handle = asyncio.run(_seed_legacy_push())

    # Owner sees the legacy push in search, heatmap, and activity feed.
    search_hit = client.get("/api/v1/search/repositories", params={"org": "secret-org"}).json()[
        "items"
    ][0]
    assert sum(search_hit["activity"]) == 3
    assert datetime.fromisoformat(search_hit["updated_at"]) >= now - timedelta(seconds=5)

    owner_days = {
        d["date"]: d["count"]
        for d in client.get("/api/v1/me/contributions?range=last_year").json()["days"]
    }
    assert owner_days[now.date().isoformat()] == 5  # 3 pushed changesets + org & repo creation

    owner_pushes = client.get("/api/v1/activity", params={"category": "pushes"}).json()["items"]
    assert len(owner_pushes) == 1
    assert owner_pushes[0]["action"] == "pushed 3 changesets to"
    assert owner_pushes[0]["target"] == "secret-api"

    # Public contributions must NOT include private repo pushes.
    pub_contrib = client.get(f"/api/v1/users/{owner_handle}/contributions").json()
    pub_days = {d["date"]: d["count"] for d in pub_contrib["days"]}
    assert pub_days[now.date().isoformat()] == 1  # only org creation (repository_id is None)

    # Another user in a different org must NOT see secret-api's legacy push in activity.
    client.cookies.clear()
    _register(client, email="outsider@example.com", display_name="Outsider")
    outsider_pushes = client.get("/api/v1/activity", params={"category": "pushes"}).json()["items"]
    assert outsider_pushes == []
