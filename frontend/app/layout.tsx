import type { Metadata } from "next";

import { ApiKeyGate } from "@/components/ApiKeyGate";
import { Nav } from "@/components/Nav";

import "./globals.css";

export const metadata: Metadata = {
  title: "outbox",
  description: "Turn a job post into a sent, tracked application.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <ApiKeyGate>
          <Nav />
          <main className="mx-auto max-w-5xl px-5 py-6">{children}</main>
        </ApiKeyGate>
      </body>
    </html>
  );
}
