"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api } from "@/lib/api";
import { Button, Card, Field, Notice, inputClass } from "@/components/ui";

export default function NewDraft() {
  const router = useRouter();
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [note, setNote] = useState("");
  const [instruction, setInstruction] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit() {
    setError("");
    setBusy(true);
    try {
      const draft = file
        ? await api.draftFromScreenshot(file, note || undefined, instruction || undefined)
        : await api.draftFromText(text, note || undefined, instruction || undefined);
      router.push(`/applications/${draft.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const ready = (file !== null || text.trim().length >= 40) && !busy;

  return (
    <div className="space-y-5">
      <Card
        title="New application"
        subtitle="Paste the post, or upload a screenshot. Nothing is sent from this page."
      >
        <div className="space-y-4">
          <Field
            label="Screenshot"
            hint="PNG, JPEG, GIF or WebP. A screenshot wins over pasted text when both are given."
          >
            <input
              type="file"
              accept="image/png,image/jpeg,image/gif,image/webp"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              className="block w-full text-xs text-muted file:mr-3 file:rounded-lg file:border file:border-line file:bg-raised file:px-3 file:py-1.5 file:text-xs file:text-[#e6e9ef]"
            />
          </Field>

          <Field label="Or paste the post text" hint="At least 40 characters.">
            <textarea
              className={`${inputClass} h-40 resize-y font-mono text-xs`}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="We're hiring an AI Engineer… send your resume to careers@example.com"
            />
          </Field>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="Note for the extractor"
              hint="Only if the post is ambiguous, e.g. which of two roles you mean."
            >
              <input
                className={inputClass}
                value={note}
                onChange={(event) => setNote(event.target.value)}
                placeholder="the backend role, not the ML one"
              />
            </Field>
            <Field
              label="Note for the drafter"
              hint="Changes the wording. It cannot override the no-fabrication rule."
            >
              <input
                className={inputClass}
                value={instruction}
                onChange={(event) => setInstruction(event.target.value)}
                placeholder="mention I can start immediately"
              />
            </Field>
          </div>

          {error && <Notice kind="error">{error}</Notice>}

          <Button variant="primary" onClick={submit} disabled={!ready}>
            {busy ? "Reading the post…" : "Draft it"}
          </Button>
        </div>
      </Card>
    </div>
  );
}
