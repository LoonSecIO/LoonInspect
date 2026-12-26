import { LogOut, Moon, Sun } from "lucide-react";
import { useNavigate } from "react-router";
import { BrandIdentity } from "@/components/layout/BrandIdentity";
import { LanguageSwitcher } from "@/components/layout/LanguageSwitcher";
import { MobileNav } from "@/components/layout/MobileNav";
import { SidebarModeSwitcher } from "@/components/layout/SidebarModeSwitcher";
import { TenantSwitcher } from "@/components/layout/TenantSwitcher";
import { useAuthStore } from "@/features/auth/store";
import { useTheme } from "@/hooks/useTheme";
import { useLocale } from "@/i18n/LocaleContext";

export function Navbar() {
  const { theme, toggleTheme } = useTheme();
  const { t } = useLocale();
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const logout = useAuthStore((state) => state.logout);
  const signingOut = useAuthStore((state) => state.signingOut);

  async function handleSignOut() {
    await logout();
    navigate("/login", { replace: true });
  }

  return (
    <header className="app-navbar border-b bg-background/95 backdrop-blur">
      <div className="app-navbar-inner">
        <div className="flex items-center gap-3">
          <MobileNav />
          {/* Below `md` the sidebar is display: none whatever its mode, so a switcher
              there toggles nothing anyone can see; the drawer takes its place (#141). */}
          <div className="hidden md:block">
            <SidebarModeSwitcher />
          </div>
          <BrandIdentity />
        </div>

        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {/* Nothing on a single-tenant pod; a select past one membership (#36). */}
          <TenantSwitcher />
          <LanguageSwitcher />
          <button
            type="button"
            aria-label={theme === "dark" ? t.common.lightMode : t.common.darkMode}
            onClick={toggleTheme}
            className="flex h-9 w-9 items-center justify-center rounded-md border border-input bg-background hover:bg-accent"
          >
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>

          {user && (
            <div className="ml-1 flex items-center gap-2 border-l pl-3">
              <span className="hidden text-sm text-muted-foreground sm:inline">
                {user.displayName}
              </span>
              <button
                type="button"
                aria-label={signingOut ? t.auth.signingOut : t.auth.signOut}
                title={signingOut ? t.auth.signingOut : t.auth.signOut}
                onClick={handleSignOut}
                disabled={signingOut}
                className="flex h-9 w-9 items-center justify-center rounded-md border border-input bg-background hover:bg-accent disabled:opacity-50"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
