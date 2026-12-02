import { ExplainPanelProvider } from "@/features/explain/ExplainPanel";
import { Outlet, useLocation } from "react-router";
import { MainContainer } from "@/components/layout/MainContainer";
import { Navbar } from "@/components/layout/Navbar";
import { NavigationProvider } from "@/components/layout/NavigationProvider";
import { Sidebar } from "@/components/layout/Sidebar";
import { useChromeHeight } from "@/components/layout/useChromeHeight";
import { ErrorBoundary } from "@/features/errors/ErrorBoundary";
import { UpdateBanner } from "@/features/system/UpdateBanner";
import { UpdateCheckNotice } from "@/features/system/UpdateCheckNotice";

export function App() {
  const location = useLocation();
  const chrome = useChromeHeight();

  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      {/* One resolution of the nav tree for both of its renderings: the sidebar, and
          the drawer the navbar opens below `md` (#141). */}
      <NavigationProvider>
        {/* The header and the notices under it are one pinned stack, so the sidebar can be
            sized to the window beneath all of it (#1075). Opaque, because a notice's own
            background is a tint: pinned without this, list rows show through it. */}
        <div ref={chrome} className="sticky top-0 z-40 bg-background">
          <Navbar />
          <UpdateBanner />
          {/* The once-only notice that the update check now asks LoonSec (#819): its own strip, under the banner. */}
          <UpdateCheckNotice />
        </div>

        <div className="flex flex-1">
          <Sidebar />

          <MainContainer>
            {/* Inside the chrome, so a page that throws leaves the nav and sidebar
                standing and the user can click somewhere else — the outer boundary in
                main.tsx would replace those too. Resetting on the path is what makes
                clicking somewhere else actually work. */}
            <ErrorBoundary resetKey={location.pathname}>
              <ExplainPanelProvider><Outlet /></ExplainPanelProvider>
            </ErrorBoundary>
          </MainContainer>
        </div>
      </NavigationProvider>
    </div>
  );
}
