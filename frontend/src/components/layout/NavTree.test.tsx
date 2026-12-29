// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it } from "vitest";
import { PERMISSIONS } from "@/features/auth/types";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { NavTree } from "./NavTree";
import { navigationItems, visibleNavigation } from "./navigation";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

function at(path: string, items = navigationItems, collapsed = false) {
  render(<LocaleProvider><MemoryRouter initialEntries={[path]}><NavTree items={items} collapsed={collapsed} /></MemoryRouter></LocaleProvider>);
  return (name: string) => screen.getByRole("link", { name }).getAttribute("href");
}

it("carries only the device filter between the Devices sections, and nothing out of them", () => {
  const deviceScope = JSON.stringify({ match: "all", connectionId: 7, rules: [] });
  const href = at("/devices/groups?" + new URLSearchParams({ deviceScope, q: "Alp", sort: "rank" }));
  const scoped = "?" + new URLSearchParams({ deviceScope });
  expect(href(en.nav.devices)).toBe("/devices" + scoped);
  for (const [name, path] of [[en.nav.applications, "/devices/applications"], [en.nav.attributes, "/devices/attributes"],
    [en.nav.groups, "/devices/groups"], [en.nav.changes, "/devices/changes"]]) {
    expect(href(name)).toBe(path + scoped);
  }
  expect(href(en.nav.overview)).toBe("/");
  expect(href(en.nav.patchPlans)).toBe("/patch-plans");
  expect(href(en.nav.settings)).toBe("/settings/connections");
  expect(screen.getByRole("link", { name: en.nav.groups }).getAttribute("aria-current")).toBe("page");
});

it("adds nothing where no device filter is applied", () => {
  const href = at("/devices/groups?q=Alp");
  expect(href(en.nav.devices)).toBe("/devices");
  expect(href(en.nav.changes)).toBe("/devices/changes");
});

it.each([["en", en], ["de", de]] as const)("draws Settings as labelled groups in %s, in keyboard order, and marks the one in use", (locale, words) => {
  localStorage.setItem("locale", locale);
  at("/settings/ai");
  const headings = Object.values(words.navGroups);
  expect(screen.getAllByRole("group").map((group) => group.getAttribute("aria-labelledby"))).toHaveLength(headings.length);
  for (const heading of headings) expect(screen.getByRole("group", { name: heading })).toBeTruthy();
  const ai = within(screen.getByRole("group", { name: words.navGroups.ai }));
  // One entry since #1396: AI Activity and AI connections are sections of its page.
  expect(ai.getAllByRole("link").map((link) => link.textContent)).toEqual([words.nav.ai]);
  expect(ai.getByRole("link", { name: words.nav.ai }).getAttribute("aria-current")).toBe("page");
  // Only the group a person is in reads at full strength.
  expect(screen.getAllByRole("group").map((group) => group.querySelector("p")?.dataset.current)).toEqual(["false", "true", "false", "false", "false"]);
  // A heading is text, never a stop: the Settings links are the declared entries, in order.
  const stops = screen.getAllByRole("link").map((link) => link.getAttribute("href")).filter((href) => href?.startsWith("/settings/"));
  const settings = navigationItems.find((item) => item.labelKey === "settings");
  expect(stops).toEqual([settings?.to, ...(settings?.children ?? []).map((child) => child.to)]);
});

it("draws no heading for a viewer's two entries, or in the collapsed rail", () => {
  const viewer = visibleNavigation([PERMISSIONS.DEVICE_READ, PERMISSIONS.APP_READ, PERMISSIONS.VULN_READ], new Set());
  at("/settings/my-account", viewer);
  expect(screen.queryAllByRole("group")).toHaveLength(0);
  expect(screen.getByRole("link", { name: en.nav.support }).getAttribute("href")).toBe("/settings/support");
  cleanup();
  at("/settings/ai", navigationItems, true);
  expect(screen.queryAllByRole("group")).toHaveLength(0);
});
