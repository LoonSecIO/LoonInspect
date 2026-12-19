// @vitest-environment jsdom
/** The keyboard's place when a title's own rule is removed (#1195). The API is stubbed. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import type { JamfPatchTitleDetail } from "@/features/jamfPatch/types";
import { en } from "@/i18n/en";
import { TitlePolicyCard } from "./TitlePolicyCard";

vi.mock("@/i18n/LocaleContext", () => ({ useLocale: () => ({ locale: "en", t: en }) }));
const api = vi.hoisted(() => ({ deletePatchingOverride: vi.fn() }));
vi.mock("@/features/jamfPatch/api", async original => ({ ...await original<typeof import("@/features/jamfPatch/api")>(), ...api }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
afterEach(cleanup);

const copy = en.jamfPatch.rules;
const rule = (source: "default" | "override") => ({ id: "0AB", deviceCount: 3, devicesOutOfPolicy: null,
  policy: { maxDaysBehind: 30, maxReleasesBehind: null, maxDaysBehindSevere: null, source, exempt: false, severityAnswering: null, versions: {} } }) as unknown as JamfPatchTitleDetail;

it("leaves the keyboard on the button that stays when Use the organization's rule goes", async () => {
  let removed!: () => void;
  api.deletePatchingOverride.mockReturnValue(new Promise<void>(resolve => { removed = resolve; }));
  function Page() {
    const [title, setTitle] = useState(rule("override"));
    return <TitlePolicyCard title={title} onChanged={() => setTitle(rule("default"))} />; // The page reads the title again.
  }
  render(<MemoryRouter><Page /></MemoryRouter>);
  const edit = screen.getByRole("button", { name: copy.editOwn }), reset = screen.getByRole("button", { name: copy.useDefault });
  reset.focus();
  fireEvent.click(reset);
  // At the press: the pressed button is `disabled` while it saves, and a disabled button cannot keep the focus.
  expect([reset.hasAttribute("disabled"), document.activeElement === edit]).toEqual([true, true]);
  await act(async () => removed());
  expect(screen.queryByRole("button", { name: copy.useDefault })).toBeNull();
  expect([document.activeElement === edit, edit.textContent]).toEqual([true, copy.giveOwn]);
});
