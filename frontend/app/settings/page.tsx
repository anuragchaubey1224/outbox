"use client";

import { useEffect, useState } from "react";

import { api, clearApiKey, type Me } from "@/lib/api";
import { Button, Card, Field, Notice, inputClass, when } from "@/components/ui";

export default function Settings() {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState("");

  const [cap, setCap] = useState(25);
  const [address, setAddress] = useState("");
  const [appPassword, setAppPassword] = useState("");

  function load() {
    api
      .me()
      .then((user) => {
        setMe(user);
        setCap(user.daily_cap);
        setAddress(user.mail_address ?? "");
      })
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }

  useEffect(load, []);

  async function act(name: string, run: () => Promise<unknown>, done: string) {
    setError("");
    setInfo("");
    setBusy(name);
    try {
      await run();
      setInfo(done);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="space-y-5">
      {error && <Notice kind="error">{error}</Notice>}
      {info && <Notice kind="ok">{info}</Notice>}

      <Card title="Account">
        <dl className="space-y-1.5 text-sm">
          <Row label="Name">{me?.full_name ?? "—"}</Row>
          <Row label="Email">{me?.email ?? "—"}</Row>
          <Row label="Telegram">
            {me?.telegram_chat_id ? (
              <code className="text-xs">{me.telegram_chat_id}</code>
            ) : (
              <span className="text-muted">
                not linked — send /start to the bot, then run{" "}
                <code className="text-[11px]">cli.py telegram-link</code>
              </span>
            )}
          </Row>
          <Row label="Replies last checked">{when(me?.last_reply_check ?? null)}</Row>
        </dl>
      </Card>

      <Card
        title="Mailbox"
        subtitle="Mail is sent from here, and replies are read from here."
      >
        <div className="space-y-4">
          {me?.mail_connected ? (
            <Notice kind="ok">
              Connected as {me.mail_address}. The app password is stored encrypted and is
              never shown again.
            </Notice>
          ) : (
            <Notice>
              Not connected. For Gmail: turn on 2-Step Verification, then create a
              16-character app password at myaccount.google.com/apppasswords. Your normal
              Google password will not work over SMTP.
            </Notice>
          )}

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Address">
              <input
                className={inputClass}
                value={address}
                onChange={(event) => setAddress(event.target.value)}
                placeholder="you@gmail.com"
              />
            </Field>
            <Field label="App password" hint="Spaces are stripped automatically.">
              <input
                className={inputClass}
                type="password"
                value={appPassword}
                onChange={(event) => setAppPassword(event.target.value)}
                placeholder="abcd efgh ijkl mnop"
              />
            </Field>
          </div>

          <div className="flex gap-2">
            <Button
              variant="primary"
              disabled={busy !== "" || !address.trim() || !appPassword.trim()}
              onClick={() =>
                act(
                  "mail",
                  () => api.connectMail(address.trim(), appPassword),
                  "Mailbox connected — the sign-in was verified before saving.",
                ).then(() => setAppPassword(""))
              }
            >
              {busy === "mail" ? "Checking the sign-in…" : "Connect"}
            </Button>
            {me?.mail_connected && (
              <Button
                variant="danger"
                disabled={busy !== ""}
                onClick={() => act("unmail", api.disconnectMail, "Mailbox disconnected.")}
              >
                Disconnect
              </Button>
            )}
          </div>
        </div>
      </Card>

      <Card title="Limits">
        <div className="space-y-4">
          <Field
            label="Daily send cap"
            hint="Counted over a rolling 24 hours. Bursts of near-identical mail are what get an address flagged, so this is a safety rail rather than a quota."
          >
            <input
              className={`${inputClass} max-w-28`}
              type="number"
              min={1}
              max={200}
              value={cap}
              onChange={(event) => setCap(Number(event.target.value))}
            />
          </Field>
          <Button
            disabled={busy !== "" || cap === me?.daily_cap}
            onClick={() => act("cap", () => api.updateSettings({ daily_cap: cap }), "Cap saved.")}
          >
            {busy === "cap" ? "Saving…" : "Save"}
          </Button>
        </div>
      </Card>

      <Card title="This browser">
        <Button
          variant="danger"
          onClick={() => {
            clearApiKey();
            window.location.reload();
          }}
        >
          Forget the API key
        </Button>
      </Card>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[11rem_1fr] gap-3 border-b border-line pb-1.5 last:border-0">
      <dt className="text-xs text-muted">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
