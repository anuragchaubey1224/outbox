"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, type Application, type Stats } from "@/lib/api";
import { Badge, Card, Empty, Notice, Spinner, when } from "@/components/ui";

export default function Overview() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [apps, setApps] = useState<Application[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api.stats(), api.applications(8)])
      .then(([s, a]) => {
        setStats(s);
        setApps(a);
      })
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, []);

  if (error) return <Notice kind="error">{error}</Notice>;
  if (!stats) return <Spinner />;

  const capUsed = stats.daily_cap ? stats.sent_last_24h / stats.daily_cap : 0;

  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-4">
        <Tile label="Applications" value={String(stats.total)} />
        <Tile
          label="Sent today"
          value={`${stats.sent_last_24h} / ${stats.daily_cap}`}
          warn={capUsed >= 0.8}
        />
        <Tile
          label="Replies waiting"
          value={String(stats.replies_waiting)}
          href={stats.replies_waiting > 0 ? "/replies" : undefined}
        />
        <Tile label="Model spend" value={`$${stats.total_cost_usd.toFixed(2)}`} />
      </div>

      <Card
        title="Recent applications"
        actions={
          <Link
            href="/applications"
            className="rounded-lg border border-line bg-raised px-3 py-1.5 text-xs hover:border-muted"
          >
            All
          </Link>
        }
      >
        {apps.length === 0 ? (
          <Empty>
            Nothing yet.{" "}
            <Link href="/new" className="text-accent underline">
              Draft your first one
            </Link>
            .
          </Empty>
        ) : (
          <ul className="divide-y divide-line">
            {apps.map((app) => (
              <li key={app.id}>
                <Link
                  href={`/applications/${app.id}`}
                  className="flex items-center gap-3 py-2.5 text-sm hover:text-accent"
                >
                  <Badge value={app.status} />
                  <span className="min-w-0 flex-1 truncate">
                    {app.role_title ?? "Role not stated"}
                    {app.company && <span className="text-muted"> · {app.company}</span>}
                  </span>
                  <span className="hidden shrink-0 text-xs text-muted sm:block">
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
    </div>
  );
}

function Tile({
  label,
  value,
  href,
  warn,
}: {
  label: string;
  value: string;
  href?: string;
  warn?: boolean;
}) {
  const body = (
    <div
      className={`rounded-xl border bg-surface px-4 py-3 ${
        warn ? "border-amber-900/60" : "border-line"
      }`}
    >
      <p className="text-[11px] text-muted">{label}</p>
      <p className={`mt-1 text-xl font-semibold ${warn ? "text-amber-300" : ""}`}>
        {value}
      </p>
    </div>
  );
  return href ? (
    <Link href={href} className="block transition hover:brightness-125">
      {body}
    </Link>
  ) : (
    body
  );
}
