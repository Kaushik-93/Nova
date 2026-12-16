"use client";

import { Database, House, LayoutDashboard, MessageSquare, Moon, Sun, Table2 } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { useTheme } from "@/components/theme-toggle";
import { cn } from "@/lib/utils";

const ITEMS = [
  { href: "/", label: "Home", icon: House, also: [] as string[] },
  { href: "/chat", label: "Analytics chat", icon: MessageSquare, also: [] },
  { href: "/workbooks", label: "Workbooks", icon: Table2, also: [] },
  { href: "/dashboards", label: "Dashboards", icon: LayoutDashboard, also: ["/builder"] },
  { href: "/sources", label: "Sources", icon: Database, also: ["/skills"] },
];

/** A square rail button with its label in a tooltip, which also names it for screen readers. */
function RailButton({ label, active, children, ...props }: { label: string; active?: boolean; children: ReactNode }
  & ({ href: string; onClick?: never } | { href?: never; onClick: () => void })) {
  const className = cn("group relative flex size-10 items-center justify-center rounded-lg text-muted-foreground transition-colors",
    "hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-primary",
    active && "bg-accent text-primary hover:bg-accent hover:text-primary");
  const tip = (
    <span role="tooltip" className="pointer-events-none absolute left-full z-50 ml-2 whitespace-nowrap rounded-md bg-foreground px-2 py-1 text-xs font-medium text-background opacity-0 shadow-raised transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
      {label}
    </span>
  );
  return "href" in props && props.href ? (
    <Link href={props.href} aria-label={label} aria-current={active ? "page" : undefined} className={className}>{children}{tip}</Link>
  ) : (
    <button type="button" aria-label={label} onClick={props.onClick} className={className}>{children}{tip}</button>
  );
}

export function Nav() {
  const path = usePathname();
  const { dark, toggle } = useTheme();
  const active = (href: string, also: string[]) => (href === "/" ? path === "/" : [href, ...also].some((prefix) => path.startsWith(prefix)));

  return (
    <aside className="flex w-[60px] shrink-0 flex-col items-center border-r border-border bg-rail py-3" aria-label="Main">
      <Link href="/" aria-label="Nova home"
        className="mb-3 flex size-9 items-center justify-center rounded-xl bg-primary text-[15px] font-bold text-primary-foreground">N</Link>
      <nav className="flex flex-1 flex-col items-center gap-1">
        {ITEMS.map(({ href, label, icon: Icon, also }) => (
          <RailButton key={href} href={href} label={label} active={active(href, also)}><Icon className="size-[18px]" /></RailButton>
        ))}
      </nav>
      <RailButton label={dark ? "Light mode" : "Dark mode"} onClick={toggle}>
        {dark ? <Sun className="size-[18px]" /> : <Moon className="size-[18px]" />}
      </RailButton>
    </aside>
  );
}
