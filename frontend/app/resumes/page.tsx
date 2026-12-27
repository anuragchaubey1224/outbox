"use client";

import { useEffect, useState } from "react";

import { api, type Resume } from "@/lib/api";
import { Button, Card, Empty, Field, Notice, Spinner, inputClass } from "@/components/ui";

export default function Resumes() {
  const [resumes, setResumes] = useState<Resume[] | null>(null);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);

  const [id, setId] = useState("");
  const [label, setLabel] = useState("");
  const [targets, setTargets] = useState("");
  const [emphasises, setEmphasises] = useState("");
  const [pdf, setPdf] = useState<File | null>(null);

  function load() {
    api
      .resumes()
      .then(setResumes)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }

  useEffect(load, []);

  async function upload() {
    setError("");
    setInfo("");
    if (!pdf) return;
    setBusy(true);
    try {
      const form = new FormData();
      form.set("resume_id", id);
      form.set("label", label);
      form.set("targets", targets);
      form.set("emphasises", emphasises);
      form.set("pdf", pdf);
      setResumes(await api.uploadResume(form));
      setInfo(`Saved “${label}”.`);
      setId("");
      setLabel("");
      setTargets("");
      setEmphasises("");
      setPdf(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <Card title="Resume library" subtitle="One PDF per role family. The agent picks between them.">
        {!resumes ? (
          <Spinner />
        ) : resumes.length === 0 ? (
          <Empty>No resumes yet. Add one below.</Empty>
        ) : (
          <ul className="divide-y divide-line">
            {resumes.map((resume) => (
              <li key={resume.id} className="py-3">
                <div className="flex items-center gap-2">
                  <code className="rounded bg-raised px-1.5 py-0.5 text-[11px]">{resume.id}</code>
                  <span className="text-sm font-medium">{resume.label}</span>
                  <span className="ml-auto text-xs text-muted">
                    {resume.exists ? `${resume.size_kb} KB` : "file missing"}
                  </span>
                </div>
                {!resume.exists && (
                  <p className="mt-1 text-[11px] text-red-300">
                    {resume.filename} is listed but not on disk — nothing can be sent with it.
                  </p>
                )}
                <p className="mt-1 text-xs text-muted">
                  <span className="text-muted/70">targets:</span>{" "}
                  {resume.targets.join(", ") || "—"}
                </p>
                <p className="text-xs text-muted">
                  <span className="text-muted/70">emphasises:</span>{" "}
                  {resume.emphasises.join(", ") || "—"}
                </p>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card
        title="Add or replace"
        subtitle="Uploading with an existing id replaces that variant."
      >
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Id" hint="Short slug, e.g. ai-ml">
              <input
                className={inputClass}
                value={id}
                onChange={(event) => setId(event.target.value)}
                placeholder="ai-ml"
              />
            </Field>
            <Field label="Label">
              <input
                className={inputClass}
                value={label}
                onChange={(event) => setLabel(event.target.value)}
                placeholder="AI / ML Engineer"
              />
            </Field>
          </div>

          <Field
            label="Targets"
            hint="Role titles this variant is for, comma separated. Use the words recruiters write."
          >
            <input
              className={inputClass}
              value={targets}
              onChange={(event) => setTargets(event.target.value)}
              placeholder="ML Engineer, AI Engineer, Applied Scientist"
            />
          </Field>

          <Field
            label="Emphasises"
            hint="Skills this variant foregrounds. This is what resume selection scores against."
          >
            <input
              className={inputClass}
              value={emphasises}
              onChange={(event) => setEmphasises(event.target.value)}
              placeholder="PyTorch, RAG, Transformers, Python"
            />
          </Field>

          <Field label="PDF" hint="Max 5 MB. Only PDFs — other formats get filtered out by recruiters.">
            <input
              type="file"
              accept="application/pdf"
              onChange={(event) => setPdf(event.target.files?.[0] ?? null)}
              className="block w-full text-xs text-muted file:mr-3 file:rounded-lg file:border file:border-line file:bg-raised file:px-3 file:py-1.5 file:text-xs file:text-[#e6e9ef]"
            />
          </Field>

          {info && <Notice kind="ok">{info}</Notice>}
          {error && <Notice kind="error">{error}</Notice>}

          <Button
            variant="primary"
            onClick={upload}
            disabled={busy || !pdf || !id.trim() || !label.trim()}
          >
            {busy ? "Uploading…" : "Save"}
          </Button>
        </div>
      </Card>
    </div>
  );
}
