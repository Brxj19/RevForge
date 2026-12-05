import { useNavigate } from "@solidjs/router";
import { createQuery } from "@tanstack/solid-query";
import {
  createEffect,
  createMemo,
  createSignal,
  Match,
  on,
  onCleanup,
  Show,
  Switch,
  type Component,
} from "solid-js";
import { isRetryable, orgsApi } from "~/lib/api";
import { qk } from "~/lib/query-keys";
import {
  charCountState,
  REPO_DESCRIPTION_MAX,
  REPO_DISPLAY_NAME_MAX,
  REPO_SLUG_MAX,
  REPO_SLUG_MIN,
  REPO_SLUG_RE,
} from "~/lib/repo-limits";
import { Button, ButtonLink } from "~/ui/Button";
import { Card } from "~/ui/Card";
import { CopyLine } from "~/ui/CopyButton";
import { EmptyState, ErrorState } from "~/ui/EmptyState";
import { Field, Input, InputGroup } from "~/ui/Field";
import { RadioGroup } from "~/ui/Radio";
import { Select, type SelectOption } from "~/ui/Select";
import { Skeleton } from "~/ui/Skeleton";
import { showToast } from "~/ui/Toast";
import { DocumentPage } from "~/ui/WorkspaceLayout";
import { useCheckRepoSlug, useCreateRepo, useProvisionRepo } from "./queries";
import styles from "./new-repo.module.css";

type Visibility = "private" | "internal" | "public";

function deriveRepoSlug(name: string): string {
  return name
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, REPO_SLUG_MAX)
    .replace(/-+$/, "");
}

const NewRepoPage: Component = () => {
  const navigate = useNavigate();

  const [owner, setOwner] = createSignal("");
  const [displayName, setDisplayName] = createSignal("");
  const [slug, setSlug] = createSignal("");
  const [slugManual, setSlugManual] = createSignal(false);
  const [description, setDescription] = createSignal("");
  const [visibility, setVisibility] = createSignal<Visibility>("private");

  // Auto-derive slug from display name until the user edits the slug field directly
  createEffect(
    on(displayName, (value) => {
      if (!slugManual()) {
        setSlug(deriveRepoSlug(value));
      }
    }),
  );

  const normalizedSlug = createMemo(() => slug().trim().toLowerCase());

  // Debounced slug for server check
  const [debouncedSlug, setDebouncedSlug] = createSignal("");
  let slugTimer: ReturnType<typeof setTimeout> | undefined;

  createEffect(
    on(normalizedSlug, (s) => {
      clearTimeout(slugTimer);
      slugTimer = setTimeout(() => setDebouncedSlug(s), 300);
    }),
  );
  onCleanup(() => clearTimeout(slugTimer));

  // Load orgs the user can manage
  const orgsQuery = createQuery(() => ({
    queryKey: qk.orgs,
    queryFn: () => orgsApi.list(),
    retry: (count: number, err: unknown) => count < 2 && isRetryable(err),
  }));

  const manageableOrgs = createMemo(
    () => orgsQuery.data?.filter((o) => o.can_manage) ?? [],
  );

  // Auto-select first manageable org
  createEffect(
    on(manageableOrgs, (orgs) => {
      const first = orgs[0];
      if (first && !owner()) {
        setOwner(first.slug);
      }
    }),
  );

  const selectedOrg = createMemo(() =>
    manageableOrgs().find((o) => o.slug === owner()),
  );
  const isPersonalOwner = createMemo(() => Boolean(selectedOrg()?.is_personal));

  // Reset visibility to private if switching from a team org ("internal") to a personal workspace
  createEffect(
    on(isPersonalOwner, (isPersonal) => {
      if (isPersonal && visibility() === "internal") {
        setVisibility("private");
      }
    }),
  );

  const visibilityOptions = createMemo(() => {
    if (isPersonalOwner()) {
      return [
        {
          value: "private",
          label: "Private",
          description: "Only you can see and push to this repository",
        },
        {
          value: "public",
          label: "Public",
          description:
            "Anyone, including people who aren't signed in, can browse and clone",
        },
      ];
    }
    return [
      {
        value: "private",
        label: "Private",
        description: `Only ${owner() || "organization"} members with access can see it`,
      },
      {
        value: "internal",
        label: "Internal",
        description: `Every member of ${owner() || "the organization"} can browse and clone`,
      },
      {
        value: "public",
        label: "Public",
        description:
          "Anyone, including people who aren't signed in, can browse and clone",
      },
    ];
  });

  const ownerOptions = createMemo((): SelectOption[] =>
    manageableOrgs().map((o) => ({
      value: o.slug,
      label: o.display_name,
    })),
  );

  // Local validation
  const displayNameError = createMemo(() => {
    if (displayName().trim().length > REPO_DISPLAY_NAME_MAX) {
      return `Display name must be ${REPO_DISPLAY_NAME_MAX} characters or fewer`;
    }
    return null;
  });

  const slugError = createMemo(() => {
    if (slug().trim().length > REPO_SLUG_MAX) {
      return `Slug must be ${REPO_SLUG_MAX} characters or fewer`;
    }
    return null;
  });

  const descriptionError = createMemo(() => {
    if (description().trim().length > REPO_DESCRIPTION_MAX) {
      return `Description must be ${REPO_DESCRIPTION_MAX} characters or fewer`;
    }
    return null;
  });

  const localValidation = createMemo(() => {
    if (slugError()) return "invalid" as const;
    const s = normalizedSlug();
    if (!s) return null;
    if (s.length < REPO_SLUG_MIN || s.length > REPO_SLUG_MAX) {
      return "invalid" as const;
    }
    if (!REPO_SLUG_RE.test(s)) return "invalid" as const;
    return null;
  });

  const slugCheck = useCheckRepoSlug(() => owner(), debouncedSlug);

  const slugStatus = createMemo(() => {
    const local = localValidation();
    if (local) return local;
    const s = normalizedSlug();
    if (!s) return null;
    if (debouncedSlug() !== s) return "checking" as const;
    if (slugCheck.isPending) return "checking" as const;
    if (slugCheck.data) {
      if (slugCheck.data.available) return "available" as const;
      return slugCheck.data.reason ?? "taken";
    }
    return null;
  });

  const slugMessage = createMemo(() => {
    const err = slugError();
    if (err) return err;
    switch (slugStatus()) {
      case "available":
        return `${normalizedSlug()} is available`;
      case "taken":
        return `${normalizedSlug()} is already taken in ${owner()}`;
      case "reserved":
        return `"${normalizedSlug()}" is reserved`;
      case "invalid":
        return `Use ${REPO_SLUG_MIN} to ${REPO_SLUG_MAX} lowercase letters, numbers or single hyphens`;
      case "checking":
        return "Checking availability...";
      default:
        return "Used in repository and clone URLs";
    }
  });

  const isSlugInvalid = createMemo(() => {
    const status = slugStatus();
    return (
      Boolean(slugError()) ||
      status === "invalid" ||
      status === "taken" ||
      status === "reserved"
    );
  });

  const cloneUrl = createMemo(
    () =>
      `hg clone ssh://hg@revforge.example.dev/${owner()}/${normalizedSlug() || "…"}`,
  );

  const createRepo = useCreateRepo();
  const provisionRepo = useProvisionRepo();

  const canSubmit = () =>
    owner() !== "" &&
    displayName().trim() !== "" &&
    !displayNameError() &&
    !slugError() &&
    !descriptionError() &&
    slugStatus() === "available" &&
    !createRepo.isPending &&
    !provisionRepo.isPending;

  const handleSubmit = (e: Event) => {
    e.preventDefault();
    if (!canSubmit()) return;
    const orgSlug = owner();
    const repoSlug = normalizedSlug();
    createRepo.mutate(
      {
        org: orgSlug,
        data: {
          slug: repoSlug,
          display_name: displayName().trim(),
          description: description().trim() || undefined,
          visibility: visibility(),
        },
      },
      {
        onSuccess: () => {
          provisionRepo.mutate(
            { org: orgSlug, repo: repoSlug },
            {
              onSuccess: () => {
                showToast({ message: "Repository created" });
                navigate(
                  `/${encodeURIComponent(orgSlug)}/${encodeURIComponent(repoSlug)}`,
                );
              },
              onError: () => {
                // Repo was created but provision failed; still navigate to it
                showToast({
                  message:
                    "Repository created but provisioning failed. You can retry from the repository page.",
                  tone: "err",
                });
                navigate(
                  `/${encodeURIComponent(orgSlug)}/${encodeURIComponent(repoSlug)}`,
                );
              },
            },
          );
        },
      },
    );
  };

  return (
    <DocumentPage class={styles.page}>
      <h1 class="h1">New repository</h1>
      <p class="lead">
        It's created empty. Push your first changeset after it's provisioned.
      </p>
      <Card style={{ "margin-top": "20px" }}>
        <Switch>
          <Match when={orgsQuery.isError}>
            <ErrorState
              error={orgsQuery.error}
              what="organizations"
              size="card"
              onRetry={() => void orgsQuery.refetch()}
            />
          </Match>
          <Match when={!orgsQuery.isPending && manageableOrgs().length === 0}>
            <EmptyState
              art="no-orgs"
              size="card"
              title="No organizations you can create repositories in"
              body="Create an organization first, or ask an admin to grant you permission."
              actions={
                <ButtonLink variant="primary" href="/orgs/new">
                  Create organization
                </ButtonLink>
              }
            />
          </Match>
          <Match when={true}>
            <form onSubmit={handleSubmit}>
              <div class={styles.form}>
                <Field label="Owner">
                  <Show
                    when={!orgsQuery.isPending}
                    fallback={<Skeleton width="240px" height={36} />}
                  >
                    <Select
                      label="Owner"
                      options={ownerOptions()}
                      value={owner()}
                      onChange={setOwner}
                    />
                  </Show>
                </Field>
                <Field
                  label="Display name"
                  error={displayNameError() ?? undefined}
                >
                  <Input
                    placeholder="Payments API"
                    value={displayName()}
                    maxLength={REPO_DISPLAY_NAME_MAX}
                    onInput={(e) => setDisplayName(e.currentTarget.value)}
                    autocomplete="off"
                  />
                  <div class={styles.charCountRow}>
                    <span
                      class={styles.charCount}
                      data-state={charCountState(
                        displayName().length,
                        REPO_DISPLAY_NAME_MAX,
                      )}
                    >
                      {displayName().length}/{REPO_DISPLAY_NAME_MAX}
                    </span>
                  </div>
                </Field>
                <Field label="Slug">
                  <InputGroup
                    prefix={<span class={styles.slugPrefix}>{owner()}/</span>}
                    placeholder="payments-api"
                    value={slug()}
                    maxLength={REPO_SLUG_MAX}
                    invalid={isSlugInvalid()}
                    onInput={(
                      e: InputEvent & { currentTarget: HTMLInputElement },
                    ) => {
                      setSlugManual(true);
                      setSlug(e.currentTarget.value);
                    }}
                    autocomplete="off"
                    spellcheck={false}
                  />
                  <div class={styles.fieldMeta}>
                    <span
                      class={styles.slugStatus}
                      data-status={slugStatus() ?? undefined}
                      role={isSlugInvalid() ? "alert" : undefined}
                    >
                      {slugMessage()}
                    </span>
                    <span
                      class={styles.charCount}
                      data-state={charCountState(slug().length, REPO_SLUG_MAX)}
                    >
                      {slug().length}/{REPO_SLUG_MAX}
                    </span>
                  </div>
                </Field>
                <Field
                  label="Description"
                  optional
                  error={descriptionError() ?? undefined}
                >
                  <Input
                    value={description()}
                    maxLength={REPO_DESCRIPTION_MAX}
                    onInput={(e) => setDescription(e.currentTarget.value)}
                  />
                  <div class={styles.charCountRow}>
                    <span
                      class={styles.charCount}
                      data-state={charCountState(
                        description().length,
                        REPO_DESCRIPTION_MAX,
                      )}
                    >
                      {description().length}/{REPO_DESCRIPTION_MAX}
                    </span>
                  </div>
                </Field>
                <RadioGroup
                  label="Visibility"
                  name="visibility"
                  value={visibility()}
                  onChange={(v) => setVisibility(v as Visibility)}
                  options={visibilityOptions()}
                />
                <Field label="You'll clone it with" kind="group">
                  <CopyLine text={cloneUrl()} label="Copy clone command" />
                </Field>
              </div>
              <div class={styles.formFoot}>
                <ButtonLink variant="ghost" href="/">
                  Cancel
                </ButtonLink>
                <Button
                  variant="primary"
                  type="submit"
                  disabled={!canSubmit()}
                  loading={createRepo.isPending || provisionRepo.isPending}
                >
                  Create repository
                </Button>
              </div>
            </form>
          </Match>
        </Switch>
      </Card>
    </DocumentPage>
  );
};

export default NewRepoPage;
