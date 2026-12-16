// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it } from "vitest";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { NavTree } from "./NavTree";
import { navigationItems } from "./navigation";

afterEach(cleanup);

function at(path: string) {
  render(<LocaleProvider><MemoryRouter initialEntries={[path]}><NavTree items={navigationItems} /></MemoryRouter></LocaleProvider>);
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
