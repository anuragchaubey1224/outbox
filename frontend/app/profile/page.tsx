"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { Button, Card, Notice, Spinner } from "@/components/ui";

/**
 * The profile is edited as JSON on purpose.
 *
 * It is the one file the drafter may draw facts from, so it is worth seeing whole rather
 * than through a form that hides fields. The backend validates it against the Profile
 * model, which is the real check.
 */
export default function ProfilePage() {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .profile()
      .then((profile) => setText(JSON.stringify(profile, null, 2)))
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, []);

  async function save() {
    setError("");
    setInfo("");
    if (text === null) return;

    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch (err) {
      setError(`That is not valid JSON: ${err instanceof Error ? err.message : err}`);
      return;
    }

    setBusy(true);
    try {
      const saved = await api.putProfile(parsed);
      setText(JSON.stringify(saved, null, 2));
      setInfo("Saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card
      title="Profile"
      subtitle="Everything the agent is allowed to claim about you comes from here."
      actions={
        <Button variant="primary" onClick={save} disabled={busy || text === null}>
          {busy ? "Saving…" : "Save"}
        </Button>
      }
    >
      <div className="space-y-3">
        <Notice>
          Only list skills you can defend in an interview. The fact-checker treats this file
          as the truth, so padding it here is how a false claim reaches a recruiter.
        </Notice>
        {text === null ? (
          <Spinner />
        ) : (
          <textarea
            className="h-[28rem] w-full resize-y rounded-lg border border-line bg-raised p-3 font-mono text-xs outline-none focus:border-accent"
            value={text}
            spellCheck={false}
            onChange={(event) => setText(event.target.value)}
          />
        )}
        {info && <Notice kind="ok">{info}</Notice>}
        {error && <Notice kind="error">{error}</Notice>}
      </div>
    </Card>
  );
}
