import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Nav } from "@/components/Nav";
import "./globals.css";

export const metadata: Metadata = {
  title: "Storm Cellar Security Card Exchange",
  description: "Trade graded sports and Pokémon cards, backed by a vault and graded by Dorothy.",
};

const DEMO = process.env.NEXT_PUBLIC_DEMO_MODE !== "false";

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        {DEMO && <div className="demo-banner">Demo beta: test money, demo ownership.</div>}
        <Nav />
        <main className="wrap">{children}</main>
      </body>
    </html>
  );
}
