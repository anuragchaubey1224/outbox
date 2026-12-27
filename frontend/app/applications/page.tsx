"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, type Application } from "@/lib/api";
import { Badge, Card, Empty, Notice, Spinner, when } from "@/components/ui";

const FILTERS = ["all", "drafted", "sent", "failed", "discarded"] as const;

export default function Applications() {
  const [apps, setApps] = useState<Application[] | null>(null);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("all");
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .applications(200)
      .then(setApps)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, []);

  if (error) return <Notice kind="error">{error}</Notice>;
  if (!apps) return <Spinner />;

  const shown = filter === "all" ? apps : apps.filter((a) => a.status === filter);

  return (
    <Card
      title="Applications"
      subtitle={`${apps.length} total`}
      actions={
        <div className="flex gap-1">
          {FILTERS.map((value) => (
            <button
              key={value}
              onClick={() => setFilter(value)}
              className={`rounded-lg px-2 py-1 text-[11px] transition ${
                filter === value ? "bg-raised text-[#e6e9ef]" : "text-muted hover:text-[#e6e9ef]"
              }`}
            >
              {value}
            </button>
          ))}
        </div>
      }
    >
      {shown.length === 0 ? (
        <Empty>Nothing here.</Empty>
      ) : (
        <ul className="divide-y divide-line">
          {shown.map((app) => (
            <li key={app.id}>
              <Link
                href={`/applications/${app.id}`}
                className="flex items-center gap-3 py-2.5 text-sm hover:text-accent"
              >
                <span className="w-9 shrink-0 text-right text-xs text-muted">#{app.id}</span>
                <Badge value={app.status} />
                <span className="min-w-0 flex-1 truncate">
                  {app.role_title ?? "Role not stated"}
                  {app.company && <span className="text-muted"> · {app.company}</span>}
                </span>
                <span className="hidden shrink-0 text-xs text-muted md:block">
                  {app.recipient_email}
                </span>
                <span className="shrink-0 text-xs text-muted">
                  {when(app.sent_at ?? app.created_at)}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
