from __future__ import annotations

from tests.auth_helpers import register_and_login

ORIGIN_HEADERS = {"Origin": "http://localhost:5173"}


def _csrf_headers(client) -> dict[str, str]:
    csrf_token = client.cookies.get("revforge_csrf")
    assert csrf_token is not None
    return {"X-CSRF-Token": csrf_token, **ORIGIN_HEADERS}


def test_verified_user_gets_personal_org_and_can_create_repo(client) -> None:
    register_and_login(
        client,
        email="bob@example.com",
        display_name="Bob",
        password="StrongPassword123",
    )

    orgs_resp = client.get("/api/v1/organizations")
    assert orgs_resp.status_code == 200
    orgs = orgs_resp.json()
    assert len(orgs) == 1
    personal = orgs[0]
    assert personal["slug"] == "bob"
    assert personal["display_name"] == "Bob's Org"
    assert personal["is_personal"] is True
    assert personal["viewer_role"] == "owner"
    assert personal["can_manage"] is True

    # Bob can immediately create a personal repository without creating a team org
    repo_resp = client.post(
        "/api/v1/organizations/bob/repositories",
        json={
            "slug": "side-project",
            "display_name": "Side Project",
            "description": "Personal experiments",
            "visibility": "private",
        },
        headers=_csrf_headers(client),
    )
    assert repo_resp.status_code == 201
    assert repo_resp.json()["slug"] == "side-project"
    assert repo_resp.json()["display_name"] == "Side Project"
    assert repo_resp.json()["organization_is_personal"] is True

    # Personal workspaces do not allow "internal" visibility on create or update
    internal_create = client.post(
        "/api/v1/organizations/bob/repositories",
        json={
            "slug": "internal-not-allowed",
            "display_name": "Internal Not Allowed",
            "visibility": "internal",
        },
        headers=_csrf_headers(client),
    )
    assert internal_create.status_code == 422

    internal_update = client.patch(
        "/api/v1/organizations/bob/repositories/side-project",
        json={"visibility": "internal"},
        headers=_csrf_headers(client),
    )
    assert internal_update.status_code == 422


def test_personal_org_guardrails_and_editability(client) -> None:
    register_and_login(
        client,
        email="alice@example.com",
        display_name="Alice",
        password="StrongPassword123",
    )
    register_and_login(
        client,
        email="bob@example.com",
        display_name="Bob",
        password="StrongPassword123",
    )

    headers = _csrf_headers(client)

    # Personal org cannot add members or send invitations
    add_member = client.post(
        "/api/v1/organizations/bob/members",
        json={"user": "alice@example.com", "role": "member"},
        headers=headers,
    )
    assert add_member.status_code == 403

    invite = client.post(
        "/api/v1/organizations/bob/invitations",
        json={"email": "alice@example.com", "role": "member"},
        headers=headers,
    )
    assert invite.status_code == 403

    # Cannot demote or remove the sole owner of a personal org
    members = client.get("/api/v1/organizations/bob/members").json()["items"]
    assert len(members) == 1
    bob_member_id = members[0]["id"]

    demote = client.patch(
        f"/api/v1/organizations/bob/members/{bob_member_id}",
        json={"role": "admin"},
        headers=headers,
    )
    assert demote.status_code == 403

    remove = client.delete(
        f"/api/v1/organizations/bob/members/{bob_member_id}",
        headers=headers,
    )
    assert remove.status_code == 403

    # Owner CAN rename or update description of their personal org
    rename = client.patch(
        "/api/v1/organizations/bob",
        json={"display_name": "Bob Personal Lab", "description": "My scratchpad"},
        headers=headers,
    )
    assert rename.status_code == 200
    assert rename.json()["display_name"] == "Bob Personal Lab"
    assert rename.json()["is_personal"] is True


def test_personal_org_isolation_and_namespace_uniqueness(client) -> None:
    register_and_login(
        client,
        email="bob@example.com",
        display_name="Bob",
        password="StrongPassword123",
    )
    bob_headers = _csrf_headers(client)
    assert (
        client.post(
            "/api/v1/organizations/bob/repositories",
            json={
                "slug": "secret-notes",
                "display_name": "Secret Notes",
                "visibility": "private",
            },
            headers=bob_headers,
        ).status_code
        == 201
    )

    register_and_login(
        client,
        email="alice@example.com",
        display_name="Alice",
        password="StrongPassword123",
    )
    alice_headers = _csrf_headers(client)

    # Alice cannot view Bob's personal org or private repo
    assert client.get("/api/v1/organizations/bob").status_code == 404
    assert client.get("/api/v1/organizations/bob/repositories/secret-notes").status_code == 404

    # Alice cannot claim "bob" as an organization slug
    check_org = client.get("/api/v1/organizations/check-slug", params={"s": "bob"})
    assert check_org.status_code == 200
    assert check_org.json() == {"available": False, "reason": "taken"}

    create_conflict = client.post(
        "/api/v1/organizations",
        json={"slug": "bob", "display_name": "Fake Bob Org"},
        headers=alice_headers,
    )
    assert create_conflict.status_code == 409

    # Create a real team org "acme"
    assert (
        client.post(
            "/api/v1/organizations",
            json={"slug": "acme", "display_name": "Acme Corp"},
            headers=alice_headers,
        ).status_code
        == 201
    )

    # "acme" is unavailable as a user handle too
    check_handle = client.get("/api/v1/users/check-handle", params={"h": "acme"})
    assert check_handle.status_code == 200
    assert check_handle.json() == {"available": False, "reason": "taken"}

    # Personal orgs are excluded from org search directory and public user org list
    search_orgs = client.get("/api/v1/search/organizations")
    assert search_orgs.status_code == 200
    org_slugs = [item["slug"] for item in search_orgs.json()["items"]]
    assert "acme" in org_slugs
    assert "bob" not in org_slugs
    assert "alice" not in org_slugs

    profile = client.get("/api/v1/users/alice")
    assert profile.status_code == 200
    assert profile.json()["organizations"] == [{"slug": "acme", "display_name": "Acme Corp"}]
