# RevForge Namespace & Collaboration Model Redesign

## Current state

Everything is org-centric. A "personal organization" (`is_personal=True`) is auto-created
at email verification. Repos always belong to an org. The authorization layer requires
org membership for `RepositoryPermission` grants to take effect — meaning nobody outside
the org can collaborate on a repo, and personal orgs block adding members entirely.

Result: **collaboration on personal repos is impossible.**

---

## Backend modelling changes

### 1. Decouple RepositoryPermission from org membership

`authorization.py:75` currently requires both an explicit permission AND org membership.
Change it so a `RepositoryPermission` row alone grants access, regardless of org membership.
This is the single most impactful fix — it unlocks collaborators everywhere.

### 2. Collaborator invite API

New endpoints that create `RepositoryPermission` rows for any registered user:

- `PUT /{owner}/{repo}/collaborators/{username}` — invite with role (read/write/admin)
- `GET /{owner}/{repo}/collaborators` — list direct grants
- `DELETE /{owner}/{repo}/collaborators/{username}` — remove

These work for both personal-namespace repos and org repos ("outside collaborators").

### 3. Drop "internal" visibility for personal repos

Internal means "every org member can read" — personal orgs have one member (you), so it's
meaningless. The backend should reject `visibility=internal` when the owning org is personal.

### 4. Fork support

New column on `repositories`:
```
forked_from_repository_id UUID REFERENCES repositories(id) NULL
```

New endpoints:
- `POST /{owner}/{repo}/forks` — create fork (pick destination namespace + optional rename)
- `GET /{owner}/{repo}/forks` — list forks with counts

Forks are full repo copies that track their upstream. Pull requests can cross namespace
boundaries (e.g. PR from `bob/repo` into `alice/repo`).

### 5. VCS type

New column on `repositories`:
```
vcs_type VARCHAR(10) NOT NULL DEFAULT 'hg'  -- 'hg' | 'git'
```

Set at creation time, immutable. The domain layer (permissions, PRs, webhooks, audit) is
VCS-agnostic. Only the storage layer, protocol gateways, and read service differ.

### 6. URL routing: `/{owner}/{repo}`

Owner is a user handle or org slug. The backend already resolves this since personal org
slugs match user handles. No table changes needed — just ensure API routes accept owner
generically rather than always calling it `organization_slug`.

### 7. Registration flow

Keep the current flow: sign-up → email verification → `ensure_personal_organization()`.
The personal org is invisible infrastructure, not a user-facing concept. No changes needed
to the registration logic itself — just to how the frontend presents it.

### 8. Pending invitations table (optional, future)

For collaborator invites to users who haven't accepted yet:
```
collaborator_invitations (repo_id, inviter_user_id, invitee_user_id, role, status, created_at, expires_at)
```

---

## Frontend UI changes

### 1. Kill the org switcher as primary navigation

The current sidebar has an org switcher dropdown that scopes everything to one org at a
time. Remove this. The user should see a unified view across all namespaces.

### 2. New sidebar structure

```
Home (dashboard)
Your repositories
Explore

── Your organizations ──
  Sigma
  Acme Labs
  + New organization

── Prototype ──
  Screens & API map
  UI kit
```

No "current org" concept. Orgs are just links you visit, not a mode you switch into.

### 3. Dashboard / Home page

Shows activity and repos across ALL namespaces:
- Recent repositories (yours + ones you collaborate on + org repos)
- Recent activity feed (across all namespaces)
- Suggested repos to explore

Not scoped to any single org.

### 4. "Your repositories" page

Lists all repos you own or collaborate on, across all namespaces:
- `brxj19/dotfiles` (yours)
- `brxj19/react-dashboard` (yours)
- `sigma/payments-api` (org, write)
- `acme-labs/hg-fastexport` (collaborator, read)

Filters: All / Personal / by org. Search. Sort by updated/name/stars.

### 5. Profile page (`/{username}`) — first-class

Tabs: Repositories | Forks | Contributed

Shows:
- Avatar, bio, email, orgs
- Public repos owned by this user
- Forks (repos with forked_from)
- Repos the user has contributed to
- Activity heatmap

This is the user's public identity. Equivalent to `github.com/username`.

### 6. Organization page (`/org/{slug}`) — a team space you visit

Shows org's repos, members, teams, settings. You navigate TO it, you don't "switch into" it.
No global state change when you click an org.

### 7. New repository page

Owner picker at top:
```
Owner: [brxj19 ▼]        (your namespace — default)
        ─────────
        brxj19             Your personal namespace
        ─────────
        Sigma              Organization
        Acme Labs          Organization
```

VCS picker:
```
Version control:  ○ Mercurial    ○ Git
```

Visibility (changes based on owner):
- Personal owner → Public / Private only
- Org owner → Public / Internal / Private

Clone URL preview updates dynamically based on all three choices.

### 8. Repo header

```
brxj19 / dotfiles  [hg]  [public]
Forked from sigma/dotfiles          ← only if forked

[Watch]  [Fork 3]  [Clone ▼]
```

- VCS badge (hg/git)
- Fork count + fork button (opens dialog to pick destination namespace)
- "Forked from" link if applicable

### 9. Repo settings → Collaborators tab

```
Collaborators
Invite anyone by username or email — they don't need to be in the organization.

[Invite collaborator]

Person          Role      Source              Actions
─────────────────────────────────────────────────────
Brxj19          owner     Namespace owner     —
Tatwa Prasad    write     Direct invite       [Role ▼] [Remove]
Alice           read      Direct invite       [Role ▼] [Remove]
Bhuvnesh Kumar  admin     Organization role   —  (inherited, can't change here)
```

Two sources: "Direct invite" (RepositoryPermission) and "Organization role" (inherited).
Inherited ones can't be changed from the repo — go to org settings.

### 10. Fork dialog

```
Fork sigma-reckitt
Create a copy under your namespace or an organization.

Destination:
  ● brxj19          Your personal namespace
  ○ Sigma           3 repositories
  ○ Acme Labs       12 repositories

Repository name: [sigma-reckitt]
You can rename the fork.

[Cancel]  [Create fork]
```

### 11. Clone popup

Shows VCS-appropriate commands:
```
Clone sigma-reckitt  [hg]
[SSH]  [HTTPS]

hg clone ssh://hg@revforge.sigma.dev/sigma/sigma-reckitt  [copy]
Uses the SSH key "MacBook Pro". Manage keys
```

For git repos: `git clone ssh://git@...`

### 12. Registration page

```
Create your account

Username    [brxj19]
            This will be your namespace: revforge.dev/brxj19

Email       [brajesh@sigma.dev]
Password    [••••••••]

[Create account]
```

No mention of organizations. Username is prominently positioned as "your namespace."

### 13. Landing page

```
One forge for Mercurial and Git.

Host Mercurial and Git repositories on your own servers.
Personal namespaces, forks, collaborators, and code review — all self-hosted.

[Install in 5 minutes]  [See a live repository]

✓ Open source  ✓ Mercurial + Git  ✓ Forks and collaborators  ✓ Self-hosted
```

### 14. Explore page

Shows repos across all namespaces with VCS badges. Filter by language, VCS type, visibility.
No org-scoping.

### 15. Visibility options summary

| Owner type | Available visibilities |
|---|---|
| Personal namespace | Public, Private |
| Organization | Public, Internal, Private |

### 16. Navigation URLs

```
/                           Dashboard (home)
/new                        New repository
/{username}                 User profile
/{owner}/{repo}             Repository (owner = username or org slug)
/{owner}/{repo}/settings    Repo settings (including collaborators)
/org/{slug}                 Organization overview
/org/{slug}/settings        Organization settings
/org/{slug}/members         Organization members
/explore                    Explore all public repos
/settings/profile           Your account settings
```
