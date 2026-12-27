"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, type Reply } from "@/lib/api";
import { Badge, Button, Card, Empty, Notice, Spinner, when } from "@/components/ui";

export default function Replies() {
  const [replies, setReplies] = useState<Reply[] | null>(null);
  const [pendingOnly, setPendingOnly] = useState(true);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);

  function load(pending: boolean) {
    api
      .replies(pending)
      .then(setReplies)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }

  useEffect(() => load(pendingOnly), [pendingOnly]);

  async function poll() {
    setError("");
    setInfo("");
    setBusy(true);
    try {
      const result = await api.pollReplies();
      setInfo(
        `Checked ${result.checked} message(s), ${result.matched} matched an application, ${result.new} new.`,
      );
      load(pendingOnly);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card
      title="Replies"
      subtitle="Classified and drafted, never sent on their own."
      actions={
        <>
          <Button onClick={() => setPendingOnly(!pendingOnly)}>
            {pendingOnly ? "Show all" : "Only waiting"}
          </Button>
          <Button variant="primary" onClick={poll} disabled={busy}>
            {busy ? "Reading the mailbox…" : "Check now"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {info && <Notice kind="ok">{info}</Notice>}
        {error && <Notice kind="error">{error}</Notice>}

        {!replies ? (
          <Spinner />
        ) : replies.length === 0 ? (
          <Empty>Nothing waiting.</Empty>
        ) : (
          <ul className="space-y-3">
            {replies.map((reply) => (
              <li key={reply.id} className="rounded-lg border border-line bg-raised p-3">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <Badge value={reply.kind} />
                  {reply.action_required && !reply.handled && (
                    <span className="rounded bg-accent px-1.5 py-0.5 text-[10px] font-semibold text-ink">
                      needs you
                    </span>
                  )}
                  <span className="text-muted">
                    {reply.from_name ? `${reply.from_name} · ` : ""}
                    {reply.from_email}
                  </span>
                  <span className="ml-auto text-muted">{when(reply.received_at)}</span>
                </div>

                <p className="mt-2 text-sm">{reply.summary}</p>

                {reply.matched_by === "sender" && (
                  <p className="mt-1 text-[11px] text-muted">
                    Matched by sender address, not by threading — double-check it belongs to
                    this application.
                  </p>
                )}

                <details className="mt-2">
                  <summary className="cursor-pointer text-xs text-muted hover:text-accent">
                    What they wrote
                  </summary>
                  <p className="prewrap mt-2 text-xs text-muted">{reply.body}</p>
                </details>

                {reply.suggested_reply && (
                  <details className="mt-2" open>
                    <summary className="cursor-pointer text-xs text-muted hover:text-accent">
                      Suggested reply
                    </summary>
                    <p className="prewrap mt-2 rounded-lg border border-line bg-surface p-3 text-sm">
                      {reply.suggested_reply}
                    </p>
                    <p className="mt-1.5 text-[11px] text-muted">
                      Send it from the Telegram notification, or copy it into your mail client.
                      The dashboard does not send replies.
                    </p>
                  </details>
                )}

                <div className="mt-3 flex items-center gap-2">
                  {!reply.handled && (
                    <Button
                      onClick={async () => {
                        await api.markHandled(reply.id);
                        load(pendingOnly);
                      }}
                    >
                      Mark handled
                    </Button>
                  )}
                  <Link
                    href="/applications"
                    className="text-xs text-muted hover:text-accent"
                  >
                    Open the application
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
