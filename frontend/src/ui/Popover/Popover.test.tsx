import { render, screen, waitFor } from "@solidjs/testing-library";
import userEvent from "@testing-library/user-event";
import { createSignal } from "solid-js";
import { describe, expect, it } from "vitest";
import { Button } from "../Button";
import { Popover } from "./Popover";

describe("Popover", () => {
  it("opens from its trigger, labels the dialog and restores focus on Escape", async () => {
    render(() => (
      <Popover
        trigger="button"
        triggerContent="Clone"
        title="Clone sigma-reckitt"
      >
        <button type="button">Copy</button>
      </Popover>
    ));
    const trigger = screen.getByRole("button", { name: "Clone" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(trigger);
    const dialog = await screen.findByRole("dialog", {
      name: "Clone sigma-reckitt",
    });
    expect(dialog).toBeInTheDocument();
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    await userEvent.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(trigger).toHaveFocus();
  });

  it("closes a controlled Button-triggered popover on second click and on outside click", async () => {
    function Controlled() {
      const [open, setOpen] = createSignal(false);
      return (
        <div>
          <button type="button">Outside</button>
          <Popover
            open={open()}
            onOpenChange={setOpen}
            trigger={Button}
            triggerProps={{ variant: "primary" }}
            triggerContent="Clone"
            title="Clone payements-api"
          >
            <button type="button">Copy URL</button>
          </Popover>
        </div>
      );
    }

    render(() => <Controlled />);
    const trigger = screen.getByRole("button", { name: "Clone" });
    const outside = screen.getByRole("button", { name: "Outside" });

    // Open, then close by clicking the trigger again.
    await userEvent.click(trigger);
    expect(
      await screen.findByRole("dialog", { name: "Clone payements-api" }),
    ).toBeInTheDocument();
    await userEvent.click(trigger);
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    // Re-open, then close by clicking outside the popover.
    await userEvent.click(trigger);
    expect(
      await screen.findByRole("dialog", { name: "Clone payements-api" }),
    ).toBeInTheDocument();
    await userEvent.click(outside);
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });
});
