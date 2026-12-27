"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Overview" },
  { href: "/new", label: "New" },
  { href: "/applications", label: "Applications" },
  { href: "/replies", label: "Replies" },
  { href: "/resumes", label: "Resumes" },
  { href: "/profile", label: "Profile" },
  { href: "/settings", label: "Settings" },
];

export function Nav() {
  const pathname = usePathname();
  const [waiting, setWaiting] = useState(0);

  useEffect(() => {
    api
      .stats()
      .then((s) => setWaiting(s.replies_waiting))
      .catch(() => setWaiting(0));
  }, [pathname]);

  return (
    <nav className="sticky top-0 z-10 border-b border-line bg-ink/90 backdrop-blur">
      <div className="mx-auto flex max-w-5xl items-center gap-1 px-5 py-3">
        <Link href="/" className="mr-4 text-sm font-semibold tracking-tight">
          outbox
        </Link>
        {LINKS.map((link) => {
          const active =
            link.href === "/" ? pathname === "/" : pathname.startsWith(link.href);
          return (
            <Link
              key={link.href}
              href={link.href}
              className={`rounded-lg px-2.5 py-1.5 text-xs transition ${
                active ? "bg-raised text-[#e6e9ef]" : "text-muted hover:text-[#e6e9ef]"
              }`}
            >
              {link.label}
              {link.href === "/replies" && waiting > 0 && (
                <span className="ml-1.5 rounded bg-accent px-1 text-[10px] font-semibold text-ink">
                  {waiting}
                </span>
              )}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
