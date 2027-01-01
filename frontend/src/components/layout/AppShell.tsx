import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FileText,
  LayoutDashboard,
  ListChecks,
  LogOut,
  MessageSquare,
  Search,
  Sparkles,
  Users,
  type LucideIcon,
} from "lucide-react";
import { authApi } from "@/api/auth";
import { cn } from "@/lib/cn";
import { useAuthStore } from "@/store/authStore";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  adminOnly?: boolean;
  end?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/documents", label: "Documents", icon: FileText },
  { to: "/chat", label: "Chat", icon: MessageSquare },
  { to: "/explore", label: "Explore", icon: Search },
  { to: "/analytics/logs", label: "Usage logs", icon: ListChecks },
  { to: "/team", label: "Team", icon: Users, adminOnly: true },
];

export function AppShell() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const setUser = useAuthStore((s) => s.setUser);
  const clearSession = useAuthStore((s) => s.clearSession);
  const [signingOut, setSigningOut] = useState(false);

  // Keeps the stored profile (notably the role) in sync with the server; also
  // triggers the token-refresh flow early if the stored access token is stale.
  useQuery({
    queryKey: ["auth", "me"],
    queryFn: async () => {
      const me = await authApi.me();
      setUser(me);
      return me;
    },
    staleTime: 5 * 60_000,
  });

  const items = NAV_ITEMS.filter((item) => !item.adminOnly || user?.role === "admin");

  async function handleLogout() {
    setSigningOut(true);
    const refreshToken = useAuthStore.getState().refreshToken;
    try {
      // Best effort: revoke server-side, but never block signing out locally.
      if (refreshToken) await authApi.logout(refreshToken);
    } catch {
      /* ignore */
    }
    clearSession();
    // Cached responses belong to the previous user/tenant -- drop them all.
    queryClient.clear();
    navigate("/login", { replace: true });
  }

  return (
    <div className="flex h-full flex-col md:flex-row">
      <aside className="flex shrink-0 flex-col border-b border-slate-200 bg-white md:w-60 md:border-r md:border-b-0">
        <div className="flex items-center gap-2 px-4 py-3 md:py-5">
          <div className="flex size-8 items-center justify-center rounded-md bg-brand-600 text-white">
            <Sparkles className="size-4" aria-hidden />
          </div>
          <span className="text-sm font-semibold text-slate-900">AI Engine</span>
          {/* Small screens have no room for the account panel below. */}
          <button
            type="button"
            onClick={handleLogout}
            disabled={signingOut}
            className="ml-auto flex items-center gap-2 rounded-md px-3 py-2 text-sm text-slate-600 hover:bg-slate-100 disabled:opacity-60 md:hidden"
          >
            <LogOut className="size-4" aria-hidden />
            Sign out
          </button>
        </div>

        <nav aria-label="Main" className="flex gap-1 overflow-x-auto px-2 pb-2 md:flex-1 md:flex-col md:overflow-visible md:pb-0">
          {items.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium whitespace-nowrap transition-colors",
                  isActive ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-100"
                )
              }
            >
              <Icon className="size-4" aria-hidden />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="hidden border-t border-slate-100 p-3 md:block">
          <div className="mb-2 px-1">
            <p className="truncate text-sm font-medium text-slate-900">{user?.full_name ?? user?.email}</p>
            <p className="truncate text-xs text-slate-500">
              {user?.email} · {user?.role}
            </p>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            disabled={signingOut}
            className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-sm text-slate-600 hover:bg-slate-100 disabled:opacity-60"
          >
            <LogOut className="size-4" aria-hidden />
            Sign out
          </button>
        </div>
      </aside>

      <main className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto h-full max-w-6xl p-4 md:p-8">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
