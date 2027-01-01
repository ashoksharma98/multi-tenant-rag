import { Suspense, useState } from "react";
import { Outlet, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog } from "radix-ui";
import { Menu } from "lucide-react";
import { authApi } from "@/api/auth";
import { Logo } from "@/components/Logo";
import { Button } from "@/components/ui/Button";
import { useAuthStore } from "@/store/authStore";
import { Sidebar } from "./Sidebar";

export function AppShell() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const setUser = useAuthStore((s) => s.setUser);
  const clearSession = useAuthStore((s) => s.clearSession);
  const [signingOut, setSigningOut] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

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

  const sidebar = <Sidebar onNavigate={() => setMenuOpen(false)} onSignOut={handleLogout} signingOut={signingOut} />;

  return (
    <div className="flex h-dvh flex-col md:flex-row">
      <a
        href="#content"
        className="sr-only z-50 rounded-lg bg-ink px-4 py-2 text-white focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>

      <aside className="hidden w-60 shrink-0 border-r border-line md:block">{sidebar}</aside>

      <header className="flex h-14 shrink-0 items-center justify-between border-b border-line px-4 md:hidden">
        <Logo />
        <Dialog.Root open={menuOpen} onOpenChange={setMenuOpen}>
          <Dialog.Trigger asChild>
            <Button variant="ghost" size="icon" aria-label="Open menu" className="-mr-2">
              <Menu className="size-5" aria-hidden />
            </Button>
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 z-40 bg-ink/30 data-[state=closed]:animate-fade-out data-[state=open]:animate-fade-in" />
            <Dialog.Content
              aria-describedby={undefined}
              className="fixed inset-y-0 left-0 z-40 w-72 bg-canvas shadow-overlay focus:outline-none data-[state=closed]:animate-drawer-out data-[state=open]:animate-drawer-in"
            >
              <Dialog.Title className="sr-only">Menu</Dialog.Title>
              {sidebar}
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      </header>

      <main id="content" tabIndex={-1} className="min-h-0 flex-1 overflow-y-auto focus:outline-none">
        <Suspense>
          <Outlet />
        </Suspense>
      </main>
    </div>
  );
}
