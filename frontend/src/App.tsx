import { ExplainPanelProvider } from "@/features/explain/ExplainPanel";
import { Outlet, useLocation } from "react-router";
import { MainContainer } from "@/components/layout/MainContainer";
import { Navbar } from "@/components/layout/Navbar";
import { NavigationProvider } from "@/components/layout/NavigationProvider";
import { Sidebar } from "@/components/layout/Sidebar";
import { ErrorBoundary } from "@/features/errors/ErrorBoundary";
import { UpdateBanner } from "@/features/system/UpdateBanner";
import { UpdateCheckNotice } from "@/features/system/UpdateCheckNotice";

export function App() {
  const location = useLocation();

  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      {/* One resolution of the nav tree for both of its renderings: the sidebar, and
          the drawer the navbar opens below `md` (#141). */}
      <NavigationProvider>
        <Navbar />
        <UpdateBanner />
        {/* The once-only notice that the update check now asks LoonSec (#819): its own strip, under the banner. */}
        <UpdateCheckNotice />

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
