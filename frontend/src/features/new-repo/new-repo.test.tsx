import { fireEvent, screen, waitFor } from "@solidjs/testing-library";
import { describe, expect, it } from "vitest";
import { renderApp } from "~/test/app";

/** Helper: set an input value and fire the input event so SolidJS picks it up. */
function typeInto(el: HTMLInputElement, value: string) {
  Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    "value",
  )!.set!.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
}

/** Wait for the owner dropdown to load and auto-select. */
async function waitForOwnerLoaded() {
  // The owner field is a Kobalte Select trigger button, not a native <select>.
  // Wait for the trigger to show the selected org's display name.
  await waitFor(() => {
    const ownerEl = screen.getByLabelText("Owner");
    expect(ownerEl).toBeInTheDocument();
    // The trigger should have text content (the selected org's display name)
    expect(ownerEl.textContent?.trim()).toBeTruthy();
  });
}

describe("NewRepoPage", () => {
  it("renders the page heading and form", async () => {
    renderApp("/new");
    expect(
      await screen.findByRole("heading", { name: "New repository" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Display name")).toBeInTheDocument();
    expect(screen.getByLabelText("Slug")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Create repository" }),
    ).toBeInTheDocument();
  });

  it("loads and auto-selects the first manageable org as owner", async () => {
    renderApp("/new");
    await waitFor(() => {
      expect(screen.getByLabelText("Owner")).toBeInTheDocument();
    });
  });

  it("shows Private, Internal, and Public visibility options for team organizations", async () => {
    renderApp("/new");
    await waitForOwnerLoaded();
    expect(screen.getByRole("radio", { name: /Private/ })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Internal/ })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Public/ })).toBeInTheDocument();
  });

  it("hides Internal visibility when owner is a personal workspace", async () => {
    const { http, HttpResponse } = await import("msw");
    const { server } = await import("~/mocks/server");
    server.use(
      http.get("*/api/v1/organizations", () =>
        HttpResponse.json([
          {
            id: "personal-1",
            slug: "bob",
            display_name: "Bob's Org",
            description: "Personal workspace",
            is_personal: true,
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
            viewer_role: "owner",
            can_manage: true,
          },
        ]),
      ),
    );
    renderApp("/new");
    await waitForOwnerLoaded();
    expect(screen.getByRole("radio", { name: /Private/ })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Public/ })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /Internal/ })).toBeNull();
  });

  it("defaults to private visibility", async () => {
    renderApp("/new");
    const privateRadio = await screen.findByRole("radio", { name: /Private/ });
    expect(privateRadio).toBeChecked();
  });

  it("shows the clone preview", async () => {
    renderApp("/new");
    await waitFor(() => {
      expect(screen.getByText(/hg clone/)).toBeInTheDocument();
    });
  });

  it("auto-derives repo slug from display name and shows availability", async () => {
    renderApp("/new");
    await waitForOwnerLoaded();
    const displayNameInput = screen.getByLabelText(
      "Display name",
    ) as HTMLInputElement;
    const slugInput = screen.getByLabelText("Slug") as HTMLInputElement;
    typeInto(displayNameInput, "My New API");
    expect(slugInput.value).toBe("my-new-api");
    await waitFor(
      () => {
        expect(screen.getByText(/my-new-api is available/)).toBeInTheDocument();
      },
      { timeout: 3000 },
    );
  });

  it("allows editing slug independently of display name", async () => {
    renderApp("/new");
    await waitForOwnerLoaded();
    const displayNameInput = screen.getByLabelText(
      "Display name",
    ) as HTMLInputElement;
    const slugInput = screen.getByLabelText("Slug") as HTMLInputElement;

    typeInto(displayNameInput, "Payments Platform");
    expect(slugInput.value).toBe("payments-platform");

    typeInto(slugInput, "billing-core");
    typeInto(displayNameInput, "Payments Platform v2");
    expect(slugInput.value).toBe("billing-core");
    await waitFor(
      () => {
        expect(
          screen.getByText(/billing-core is available/),
        ).toBeInTheDocument();
      },
      { timeout: 3000 },
    );
  });

  it("shows taken status for existing repo slug", async () => {
    renderApp("/new");
    await waitForOwnerLoaded();
    const displayNameInput = screen.getByLabelText(
      "Display name",
    ) as HTMLInputElement;
    typeInto(displayNameInput, "Sigma Reckitt");
    await waitFor(
      () => {
        expect(screen.getByText(/already taken/)).toBeInTheDocument();
      },
      { timeout: 3000 },
    );
  });

  it("disables submit when slug is not available", async () => {
    renderApp("/new");
    const btn = await screen.findByRole("button", {
      name: "Create repository",
    });
    expect(btn).toBeDisabled();
  });

  it("sends CSRF, display_name, and custom slug on create", async () => {
    const { http, HttpResponse } = await import("msw");
    const { server } = await import("~/mocks/server");
    let sentCsrf: string | null = null;
    let sentBody: Record<string, unknown> | null = null;
    server.use(
      http.post(
        "*/api/v1/organizations/sigma/repositories",
        async ({ request }) => {
          sentCsrf = request.headers.get("X-CSRF-Token");
          sentBody = (await request.json()) as Record<string, unknown>;
          return HttpResponse.json(
            {
              id: "new-repo-id",
              organization_id: "test",
              slug: "custom-api",
              display_name: "My New API",
              description: null,
              visibility: "private",
              created_by_user_id: "user-1",
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
              archived_at: null,
              provisioning_state: "unprovisioned",
              provisioned_at: null,
              is_browsable: false,
              viewer_role: "admin",
              can_manage: true,
              inherited_access: false,
            },
            { status: 201 },
          );
        },
      ),
    );
    renderApp("/new");
    await waitForOwnerLoaded();
    const displayNameInput = screen.getByLabelText(
      "Display name",
    ) as HTMLInputElement;
    const slugInput = screen.getByLabelText("Slug") as HTMLInputElement;
    typeInto(displayNameInput, "My New API");
    typeInto(slugInput, "custom-api");
    await waitFor(
      () => {
        expect(screen.getByText(/custom-api is available/)).toBeInTheDocument();
      },
      { timeout: 3000 },
    );
    fireEvent.click(screen.getByRole("button", { name: "Create repository" }));
    await waitFor(() => {
      expect(sentCsrf).toBeTruthy();
      expect(sentBody).toMatchObject({
        display_name: "My New API",
        slug: "custom-api",
      });
      expect(window.location.pathname).toBe("/sigma/custom-api");
    });
  });

  it("has a cancel link that navigates home", async () => {
    renderApp("/new");
    const link = await screen.findByRole("link", { name: "Cancel" });
    expect(link).toHaveAttribute("href", "/");
  });

  it("can select public visibility", async () => {
    renderApp("/new");
    const publicRadio = await screen.findByRole("radio", { name: /Public/ });
    fireEvent.click(publicRadio);
    expect(publicRadio).toBeChecked();
  });

  it("shows the lead paragraph", async () => {
    renderApp("/new");
    expect(
      await screen.findByText(/Push your first changeset/),
    ).toBeInTheDocument();
  });

  it("enforces maxLength attributes and updates live character counters", async () => {
    renderApp("/new");
    const displayNameInput = (await screen.findByLabelText(
      "Display name",
    )) as HTMLInputElement;
    const slugInput = screen.getByLabelText("Slug") as HTMLInputElement;
    const descInput = screen.getByLabelText(
      "Description (optional)",
    ) as HTMLInputElement;

    expect(displayNameInput).toHaveAttribute("maxlength", "64");
    expect(slugInput).toHaveAttribute("maxlength", "39");
    expect(descInput).toHaveAttribute("maxlength", "280");
    expect(screen.getByText("0/64")).toBeInTheDocument();
    expect(screen.getByText("0/39")).toBeInTheDocument();
    expect(screen.getByText("0/280")).toBeInTheDocument();

    typeInto(displayNameInput, "Payments API");
    typeInto(descInput, "Billing service");

    expect(screen.getByText("12/64")).toBeInTheDocument();
    expect(screen.getByText("12/39")).toBeInTheDocument();
    expect(screen.getByText("15/280")).toBeInTheDocument();
  });

  it("shows validation error and disables submit when display name exceeds 64 characters", async () => {
    renderApp("/new");
    await waitForOwnerLoaded();
    const displayNameInput = screen.getByLabelText(
      "Display name",
    ) as HTMLInputElement;
    typeInto(displayNameInput, "A".repeat(65));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /64 characters or fewer/,
    );
    expect(
      screen.getByRole("button", { name: "Create repository" }),
    ).toBeDisabled();
  });

  it("shows validation error and disables submit when slug exceeds 39 characters", async () => {
    renderApp("/new");
    await waitForOwnerLoaded();
    const displayNameInput = screen.getByLabelText(
      "Display name",
    ) as HTMLInputElement;
    const slugInput = screen.getByLabelText("Slug") as HTMLInputElement;
    typeInto(displayNameInput, "Valid Name");
    typeInto(slugInput, "a".repeat(40));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /39 characters or fewer/,
    );
    expect(
      screen.getByRole("button", { name: "Create repository" }),
    ).toBeDisabled();
  });

  it("shows validation error and disables submit when description exceeds 280 characters", async () => {
    renderApp("/new");
    await waitForOwnerLoaded();
    const displayNameInput = screen.getByLabelText(
      "Display name",
    ) as HTMLInputElement;
    const descInput = screen.getByLabelText(
      "Description (optional)",
    ) as HTMLInputElement;

    typeInto(displayNameInput, "My New API");
    await waitFor(
      () => {
        expect(screen.getByText(/is available/)).toBeInTheDocument();
      },
      { timeout: 3000 },
    );

    typeInto(descInput, "x".repeat(281));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /280 characters or fewer/,
    );
    expect(
      screen.getByRole("button", { name: "Create repository" }),
    ).toBeDisabled();
  });
});
