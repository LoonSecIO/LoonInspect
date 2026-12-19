// @vitest-environment jsdom
/** The icon beside the version, the update notice and Settings › Support › Updates share one action (#1088): each calls
 *  the same function, which `inAppUpdate.test.ts` holds to one message that carries nothing. Nothing is fetched. */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { UpdatesBlock } from "@/features/support/UpdatesBlock";
import { BuildVersion } from "@/features/system/BuildVersion";
import { askToUpdate } from "@/features/system/inAppUpdate";
import { UpdateBanner } from "@/features/system/UpdateBanner";

vi.mock("@/i18n/LocaleContext", async () => {
  const { en: t } = await import("@/i18n/en");
  return { useLocale: () => ({ t, locale: "en" }) };
});
const api = vi.hoisted(() => ({ getVersion: vi.fn(), getUpdateStatus: vi.fn() }));
vi.mock("@/features/system/api", async (actual) => ({ ...(await actual<object>()), ...api }));
vi.mock("@/features/auth/store", async (actual) => ({ ...(await actual<object>()), useHasPermission: () => true }));
vi.mock("@/features/system/inAppUpdate", async (actual) => ({ ...(await actual<object>()), askToUpdate: vi.fn() }));
afterEach(() => {
  cleanup();
  Reflect.deleteProperty(window, "looninspectCanUpdate");
});

it("the icon, the notice and the Updates block call one and the same action", async () => {
  Object.defineProperty(window, "looninspectCanUpdate", { value: true, configurable: true });
  api.getVersion.mockResolvedValue({ version: "2026.12.10+0123abc", kind: "mac-app", appVersion: "1.6.0", appBuild: "10600.72.1" });
  api.getUpdateStatus.mockResolvedValue({ enabled: true, currentVersion: "2026.12.10+0123abc", updateAvailable: true, latestSha: null,
    checkedAt: "2026-12-10T04:00:00Z", latestTag: "v1.6.1", releaseUrl: null, reason: null, provider: "loonsec",
    providerHost: "api.next.loonsec.io", kind: "mac-app", lastBody: null, nextBody: null, nextCheckAt: null, noticePending: false });
  await act(async () => {
    render(<MemoryRouter><BuildVersion /><UpdateBanner /><UpdatesBlock /></MemoryRouter>);
  });

  const asks = screen.getAllByRole("button", { name: /Check for Updates…$/ });
  expect(asks.map((button) => button.getAttribute("aria-label") ?? button.textContent)).toEqual([
    "LoonInspect v1.6.1 is available: Check for Updates…", "Check for Updates…", "Check for Updates…"]);
  asks.forEach((button) => fireEvent.click(button));
  expect(askToUpdate).toHaveBeenCalledTimes(3);
});
