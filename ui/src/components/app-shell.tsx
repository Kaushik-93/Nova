import type { ReactNode } from "react";

import { Nav } from "@/components/nav";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <>
      <Nav />
      <main className="min-h-0 min-w-0 flex-1 overflow-auto">{children}</main>
    </>
  );
}
