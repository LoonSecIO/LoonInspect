import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { listApplications } from "@/features/devices/applicationsApi";
import { appQuery } from "./byApp";

/** The address the by-app list reads: `appQuery`'s answer through the real `listApplications`, down
 *  to the query string `GET /api/applications` receives. The rendered tests mock that function. */

vi.mock("@/config/api", () => ({ apiRequest: vi.fn(async () => ({ items: [], total: 0, page: 1, pageSize: 10, corpusAsOf: null, corpusRelease: null })) }));
afterEach(() => { vi.clearAllMocks(); });

const sent = () => String(vi.mocked(apiRequest).mock.calls.at(-1)?.[0]);

it("asks for any finding, in exposure order, under With findings", async () => {
  await listApplications({ ...appQuery("findings", null, null)!, order: "exposure", page: 1, pageSize: 10 });
  expect(sent()).toBe("/applications?hasFindings=true&order=exposure&page=1&pageSize=10");
});

it("asks for a band or KEV without the any-finding filter beside it", async () => {
  await listApplications({ ...appQuery("findings", "critical", null)!, order: "exposure" });
  expect(sent()).toBe("/applications?severity=critical&order=exposure");
  await listApplications({ ...appQuery("kev", "high", null)!, order: "exposure" });
  expect(sent()).toBe("/applications?severity=high&hasKev=true&order=exposure");
});

it("leaves the order to the route for a caller that names none", async () => {
  await listApplications({ q: "zoom" });
  expect(sent()).toBe("/applications?q=zoom");
});
