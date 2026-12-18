// SPDX-License-Identifier: AGPL-3.0-only
import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { APPEARANCE_STORAGE_KEY } from "./appearance/appearance";
import { SECTIONS } from "./navigation/routes";
import { setSystemDark } from "./test/matchMedia";
import { renderApp } from "./test/renderApp";

const root = () => document.documentElement;

describe("navigation", () => {
  it("lists every section once, in order, and marks the current page", () => {
    renderApp("/");
    const nav = screen.getByRole("navigation", { name: "Main" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual(SECTIONS.map((s) => s.path));
    expect(within(nav).getByRole("link", { current: "page" })).toHaveProperty(
      "textContent",
      "Overview",
    );
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Overview");
    expect(document.title).toBe("Overview · AEGIS");
  });

  it("navigates in place, updates the address, title and focus", async () => {
    const user = userEvent.setup();
    renderApp("/");
    await user.click(screen.getByRole("link", { name: "Settings" }));
    expect(window.location.pathname).toBe("/settings");
    const heading = screen.getByRole("heading", { level: 1 });
    expect(heading.textContent).toBe("Settings");
    expect(document.activeElement).toBe(heading);
    expect(document.title).toBe("Settings · AEGIS");
    expect(screen.getByRole("link", { current: "page" }).getAttribute("href")).toBe("/settings");
  });

  it("follows the browser back button", async () => {
    const user = userEvent.setup();
    renderApp("/");
    await user.click(screen.getByRole("link", { name: "Settings" }));
    act(() => {
      window.history.replaceState(null, "", "/");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Overview");
  });

  it("leaves modified clicks (new tab) to the browser", () => {
    renderApp("/");
    const link = screen.getByRole("link", { name: "Settings" });
    let preventedByApp: boolean | undefined;
    const observe = (event: MouseEvent) => {
      preventedByApp = event.defaultPrevented;
      event.preventDefault(); // jsdom cannot open a new tab
    };
    document.addEventListener("click", observe);
    fireEvent.click(link, { ctrlKey: true });
    document.removeEventListener("click", observe);
    expect(preventedByApp).toBe(false);
    expect(window.location.pathname).toBe("/");
  });

  it("says plainly that planned sections are not available", () => {
    renderApp("/findings");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Findings");
    expect(screen.getByText(/not available in this build/)).toBeTruthy();
    const planned = SECTIONS.filter((s) => s.availability === "planned").length;
    expect(screen.getAllByText("Planned")).toHaveLength(planned);
  });

  it("shows a not-found page for unknown addresses", () => {
    renderApp("/nowhere");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Page not found");
    expect(screen.queryByRole("link", { current: "page" })).toBeNull();
  });

  it("treats a trailing slash as the same page", () => {
    renderApp("/settings/");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Settings");
  });

  it("toggles the compact menu", async () => {
    const user = userEvent.setup();
    renderApp("/");
    const button = screen.getByRole("button", { name: "Menu" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    await user.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("navigation").dataset.open).toBe("true");
  });

  it("offers a skip link to the main content", () => {
    renderApp("/");
    expect(screen.getByRole("link", { name: "Skip to main content" }).getAttribute("href")).toBe(
      "#main",
    );
    expect(document.getElementById("main")?.tagName).toBe("MAIN");
  });

  it("labels synthetic data", () => {
    renderApp("/");
    expect(screen.getByRole("note").textContent).toMatch(/synthetic/);
    expect(screen.getByText("example.com")).toBeTruthy();
  });
});

describe("appearance settings", () => {
  it("applies and remembers the choice", async () => {
    const user = userEvent.setup();
    const first = renderApp("/settings");
    expect(root().dataset.theme).toBe("light");
    await user.click(screen.getByRole("radio", { name: "Dark" }));
    expect(root().dataset.theme).toBe("dark");
    expect(root().dataset.appearance).toBe("dark");
    expect(window.localStorage.getItem(APPEARANCE_STORAGE_KEY)).toBe("dark");

    // A later visit starts with the stored choice.
    first.unmount();
    renderApp("/settings");
    expect(screen.getByRole("radio", { name: "Dark" })).toHaveProperty("checked", true);
    expect(root().dataset.theme).toBe("dark");
  });

  it("follows the operating system in system mode only", async () => {
    const user = userEvent.setup();
    renderApp("/settings");
    expect(screen.getByRole("radio", { name: "Use system setting" })).toHaveProperty(
      "checked",
      true,
    );
    act(() => {
      setSystemDark(true);
    });
    expect(root().dataset.theme).toBe("dark");
    await user.click(screen.getByRole("radio", { name: "Light" }));
    act(() => {
      setSystemDark(true);
    });
    expect(root().dataset.theme).toBe("light");
  });

  it("picks up a change made in another tab", () => {
    renderApp("/settings");
    act(() => {
      window.localStorage.setItem(APPEARANCE_STORAGE_KEY, "dark");
      window.dispatchEvent(
        new StorageEvent("storage", { key: APPEARANCE_STORAGE_KEY, newValue: "dark" }),
      );
    });
    expect(root().dataset.theme).toBe("dark");
    expect(screen.getByRole("radio", { name: "Dark" })).toHaveProperty("checked", true);
  });

  it("warns when the browser refuses to save the choice", async () => {
    const user = userEvent.setup();
    renderApp("/settings");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    await user.click(screen.getByRole("radio", { name: "Dark" }));
    expect(root().dataset.theme).toBe("dark");
    expect(screen.getByRole("status").textContent).toMatch(/does not allow saving/);
  });
});
