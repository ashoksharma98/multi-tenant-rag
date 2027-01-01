import { Link, NavLink } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { DropdownMenu } from "radix-ui";
import {
  Activity,
  ChevronsUpDown,
  FileText,
  LayoutGrid,
  LogOut,
  MessageSquare,
  Search,
  Users,
  type LucideIcon,
} from "lucide-react";
import { tenantsApi } from "@/api/tenants";
import { Logo } from "@/components/Logo";
import { Skeleton } from "@/components/ui/Skeleton";
import { cn } from "@/lib/cn";
import { formatNumber } from "@/lib/format";
import { useAuthStore } from "@/store/authStore";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  adminOnly?: boolean;
  end?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/", label: "Dashboard", icon: LayoutGrid, end: true },
  { to: "/documents", label: "Documents", icon: FileText },
  { to: "/chat", label: "Chat", icon: MessageSquare },
  { to: "/explore", label: "Explore", icon: Search },
  { to: "/analytics/logs", label: "Usage logs", icon: Activity },
  { to: "/team", label: "Team", icon: Users, adminOnly: true },
];

interface SidebarProps {
  onNavigate: () => void;
  onSignOut: () => void;
  signingOut: boolean;
}

/** Shown beside the page on large screens, and in a drawer on small ones. */
export function Sidebar({ onNavigate, onSignOut, signingOut }: SidebarProps) {
  const user = useAuthStore((s) => s.user);
  const { data: tenant } = useQuery({ queryKey: ["tenant", "me"], queryFn: tenantsApi.me, staleTime: Infinity });
  const { data: credits } = useQuery({ queryKey: ["tenant", "credits"], queryFn: tenantsApi.credits });
  const items = NAV_ITEMS.filter((item) => !item.adminOnly || user?.role === "admin");
  const name = user?.full_name ?? user?.email ?? "";

  return (
    <div className="flex h-full flex-col px-3 py-4">
      <div className="px-2">
        <Logo />
      </div>

      <nav aria-label="Main" className="mt-7 space-y-0.5">
        {items.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            onClick={onNavigate}
            className={({ isActive }) =>
              cn(
                "flex h-9 items-center gap-3 rounded-lg px-2.5 transition-colors duration-150",
                isActive ? "bg-wash font-medium text-ink" : "text-ink-soft hover:bg-wash/60 hover:text-ink"
              )
            }
          >
            <Icon className="size-4" strokeWidth={1.75} aria-hidden />
            {label}
          </NavLink>
        ))}
      </nav>

      <div className="mt-auto">
        <Link
          to="/"
          onClick={onNavigate}
          className="flex items-baseline justify-between rounded-lg px-2.5 py-2 text-[0.8125rem] text-ink-soft transition-colors hover:bg-wash/60"
        >
          Credits left
          {credits ? (
            <span className={cn("font-medium tabular-nums", credits.credit_balance > 0 ? "text-ink" : "text-critical")}>
              {formatNumber(credits.credit_balance)}
            </span>
          ) : (
            <Skeleton className="h-3.5 w-10" />
          )}
        </Link>

        <div className="my-2 h-px bg-line" />

        <DropdownMenu.Root>
          <DropdownMenu.Trigger
            aria-label="Account"
            className="flex w-full items-center gap-2.5 rounded-lg p-2.5 text-left transition-colors hover:bg-wash/60 data-[state=open]:bg-wash"
          >
            <span
              className="flex size-8 shrink-0 items-center justify-center rounded-full bg-ink text-xs font-medium text-white uppercase"
              aria-hidden
            >
              {name.charAt(0)}
            </span>
            <span className="min-w-0 flex-1 leading-tight">
              <span className="block truncate font-medium text-ink">{name}</span>
              <span className="mt-0.5 block truncate text-xs text-ink-faint">{tenant?.name ?? "\u00a0"}</span>
            </span>
            <ChevronsUpDown className="size-4 shrink-0 text-ink-faint" aria-hidden />
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content
              side="top"
              align="start"
              sideOffset={8}
              className="z-50 w-56 origin-(--radix-dropdown-menu-content-transform-origin) rounded-xl border border-line bg-surface p-1 shadow-overlay data-[state=closed]:animate-pop-out data-[state=open]:animate-pop-in"
            >
              <div className="px-2.5 py-2">
                <p className="truncate text-ink">{user?.email}</p>
                <p className="text-xs text-ink-faint capitalize">{user?.role}</p>
              </div>
              <DropdownMenu.Separator className="my-1 h-px bg-line" />
              <DropdownMenu.Item
                onSelect={onSignOut}
                disabled={signingOut}
                className="flex h-9 cursor-pointer items-center gap-2.5 rounded-lg px-2.5 outline-none select-none data-disabled:opacity-40 data-highlighted:bg-wash"
              >
                <LogOut className="size-4 text-ink-faint" aria-hidden />
                Sign out
              </DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>
      </div>
    </div>
  );
}
