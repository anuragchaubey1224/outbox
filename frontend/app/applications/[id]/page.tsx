"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, type ApplicationDetail } from "@/lib/api";
import { Badge, Button, Card, Notice, Spinner, when } from "@/components/ui";

type Extraction = {
  required_skills?: string[];
  preferred_skills?: string[];
  required_subject_line?: string | null;
  explicit_instructions?: string[];
  ambiguities?: string[];
  apply_url?: string | null;
  deadline?: string | null;
  location?: string | null;
  work_mode?: string | null;
};

export default function ApplicationPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const id = Number(params.id);

  const [app, setApp] = useState<ApplicationDetail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [instruction, setInstruction] = useState("");

  function load() {
    api
      .application(id)
      .then(setApp)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }

  useEffect(load, [id]);

  async function act(name: string, run: () => Promise<unknown>) {
    setError("");
    setBusy(name);
    try {
      await run();
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy("");
    }
  }

  if (error && !app) return <Notice kind="error">{error}</Notice>;
  if (!app) return <Spinner />;

  const extraction: Extraction = (() => {
    try {
      return JSON.parse(app.extraction_json) as Extraction;
    } catch {
      return {};
    }
  })();

  const editable = app.status === "drafted" || app.status === "failed";

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <Link href="/applications" className="text-xs text-muted hover:text-accent">
          ← Applications
        </Link>
        <Badge value={app.status} />
        <span className="text-xs text-muted">
          #{app.id} · {when(app.sent_at ?? app.created_at)} · ${app.cost_usd.toFixed(3)}
        </span>
      </div>

      {app.error && <Notice kind="error">{app.error}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}

      <Card
        title={app.role_title ?? "Role not stated"}
        subtitle={
          <>
            {app.company ? `${app.company} · ` : ""}to {app.recipient_email} · confidence{" "}
            {(app.confidence * 100).toFixed(0)}%
          </>
        }
        actions={
          editable ? (
            <>
              <Button
                variant="primary"
                disabled={busy !== ""}
                onClick={() => act("send", () => api.send(app.id))}
              >
                {busy === "send" ? "Sending…" : "Send"}
              </Button>
              <Button
                variant="danger"
                disabled={busy !== ""}
                onClick={() => act("discard", () => api.discard(app.id))}
              >
                Discard
              </Button>
            </>
          ) : undefined
        }
      >
        <div className="space-y-3">
          <p className="text-xs text-muted">Subject</p>
          <p className="text-sm font-medium">{app.subject}</p>
          <p className="pt-2 text-xs text-muted">Body</p>
          <p className="prewrap rounded-lg border border-line bg-raised p-3 text-sm">
            {app.body}
          </p>
          <p className="text-xs text-muted">
            📎 {app.attachment_name} · from the <code>{app.resume_id}</code> resume
          </p>
        </div>
      </Card>

      {editable && (
        <Card title="Rewrite" subtitle="Re-reads nothing — it reuses the extraction above.">
          <div className="flex gap-2">
            <input
              className="w-full rounded-lg border border-line bg-raised px-3 py-2 text-sm outline-none placeholder:text-muted/60 focus:border-accent"
              value={instruction}
              onChange={(event) => setInstruction(event.target.value)}
              placeholder="shorter, and mention the pgvector project"
            />
            <Button
              disabled={busy !== ""}
              onClick={() => act("redraft", () => api.redraft(app.id, instruction || undefined))}
            >
              {busy === "redraft" ? "Rewriting…" : "Rewrite"}
            </Button>
          </div>
        </Card>
      )}

      <Card title="What the post said">
        <dl className="space-y-2 text-sm">
          {extraction.required_subject_line && (
            <Row label="Subject demanded">
              <code className="text-xs">{extraction.required_subject_line}</code>
            </Row>
          )}
          {extraction.required_skills?.length ? (
            <Row label="Required">{extraction.required_skills.join(", ")}</Row>
          ) : null}
          {extraction.preferred_skills?.length ? (
            <Row label="Preferred">{extraction.preferred_skills.join(", ")}</Row>
          ) : null}
          {extraction.location && (
            <Row label="Location">
              {extraction.location} ({extraction.work_mode})
            </Row>
          )}
          {extraction.deadline && <Row label="Deadline">{extraction.deadline}</Row>}
          {extraction.apply_url && (
            <Row label="Form">
              <span className="break-all">{extraction.apply_url}</span>
            </Row>
          )}
          {extraction.explicit_instructions?.length ? (
            <Row label="Instructions">
              <ul className="list-disc space-y-0.5 pl-4">
                {extraction.explicit_instructions.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </Row>
          ) : null}
          {extraction.ambiguities?.length ? (
            <Row label="Flagged">
              <ul className="list-disc space-y-0.5 pl-4 text-amber-300">
                {extraction.ambiguities.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </Row>
          ) : null}
        </dl>
      </Card>

      {app.replies.length > 0 && (
        <Card title={`Replies (${app.replies.length})`}>
          <ul className="space-y-3">
            {app.replies.map((reply) => (
              <li key={reply.id} className="rounded-lg border border-line bg-raised p-3">
                <div className="flex items-center gap-2 text-xs">
                  <Badge value={reply.kind} />
                  <span className="text-muted">{reply.from_email}</span>
                  <span className="ml-auto text-muted">{when(reply.received_at)}</span>
                </div>
                <p className="mt-2 text-sm">{reply.summary}</p>
                <p className="prewrap mt-2 text-xs text-muted">{reply.body}</p>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {app.status === "sent" && (
        <p className="text-center text-xs text-muted">
          Sent. Nothing on this page can un-send it.
        </p>
      )}
      <button
        onClick={() => router.refresh()}
        className="mx-auto block text-xs text-muted hover:text-accent"
      >
        Refresh
      </button>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[9rem_1fr] gap-3 border-b border-line pb-2 last:border-0">
      <dt className="text-xs text-muted">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
