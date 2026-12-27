"use client";

import { useEffect, useState } from "react";

import { api, getApiKey, setApiKey } from "@/lib/api";
import { Button, Field, Notice, inputClass } from "@/components/ui";

/**
 * Blocks the dashboard until the API key works.
 *
 * Checked against /api/me rather than merely "is a key present", so a stale or mistyped
 * key is caught here instead of surfacing as a confusing 401 on every page.
 */
export function ApiKeyGate({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<"checking" | "ok" | "needed">("checking");
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");

  async function verify() {
    if (!getApiKey()) {
      setState("needed");
      return;
    }
    try {
      await api.me();
      setState("ok");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setState("needed");
    }
  }

  useEffect(() => {
    void verify();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (state === "checking") {
    return <p className="p-10 text-center text-xs text-muted">Connecting…</p>;
  }

  if (state === "needed") {
    return (
      <div className="mx-auto mt-16 max-w-sm px-5">
        <h1 className="text-lg font-semibold">outbox</h1>
        <p className="mt-1 mb-5 text-xs text-muted">
          Enter the API key this instance was started with — the <code>API_KEY</code> value
          from the backend&apos;s <code>.env</code>.
        </p>
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            setError("");
            setApiKey(draft);
            setState("checking");
            void verify();
          }}
        >
          <Field label="API key">
            <input
              className={inputClass}
              type="password"
              value={draft}
              autoFocus
              onChange={(event) => setDraft(event.target.value)}
              placeholder="API_KEY from .env"
            />
          </Field>
          {error && <Notice kind="error">{error}</Notice>}
          <Button type="submit" variant="primary">
            Connect
          </Button>
        </form>
      </div>
    );
  }

  return <>{children}</>;
}
