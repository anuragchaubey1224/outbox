"use client";

import type { ReactNode } from "react";

export function Card({
  title,
  subtitle,
  actions,
  children,
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-xl border border-line bg-surface">
      {(title || actions) && (
        <header className="flex items-start justify-between gap-4 border-b border-line px-5 py-3.5">
          <div>
            {title && <h2 className="text-sm font-semibold">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-muted">{subtitle}</p>}
          </div>
          {actions && <div className="flex shrink-0 gap-2">{actions}</div>}
        </header>
      )}
      <div className="px-5 py-4">{children}</div>
    </section>
  );
}

type ButtonVariant = "primary" | "ghost" | "danger";

const BUTTON_STYLES: Record<ButtonVariant, string> = {
  primary: "bg-accent text-ink hover:brightness-110",
  ghost: "border border-line bg-raised text-[#e6e9ef] hover:border-muted",
  danger: "border border-red-900/60 bg-red-950/40 text-red-300 hover:border-red-700",
};

export function Button({
  children,
  onClick,
  variant = "ghost",
  disabled,
  type = "button",
  title,
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: ButtonVariant;
  disabled?: boolean;
  type?: "button" | "submit";
  title?: string;
}) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={`rounded-lg px-3 py-1.5 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${BUTTON_STYLES[variant]}`}
    >
      {children}
    </button>
  );
}

const STATUS_TONE: Record<string, string> = {
  sent: "bg-emerald-950/60 text-emerald-300 border-emerald-900/60",
  drafted: "bg-blue-950/50 text-blue-300 border-blue-900/60",
  sending: "bg-amber-950/50 text-amber-300 border-amber-900/60",
  failed: "bg-red-950/50 text-red-300 border-red-900/60",
  discarded: "bg-raised text-muted border-line",
  interview_invite: "bg-emerald-950/60 text-emerald-300 border-emerald-900/60",
  assignment: "bg-cyan-950/50 text-cyan-300 border-cyan-900/60",
  interested_needs_info: "bg-amber-950/50 text-amber-300 border-amber-900/60",
  rejection: "bg-red-950/50 text-red-300 border-red-900/60",
};

export function Badge({ value }: { value: string }) {
  const tone = STATUS_TONE[value] ?? "bg-raised text-muted border-line";
  return (
    <span className={`rounded-md border px-1.5 py-0.5 text-[11px] font-medium ${tone}`}>
      {value.replace(/_/g, " ")}
    </span>
  );
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-muted">{hint}</span>}
    </label>
  );
}

export const inputClass =
  "w-full rounded-lg border border-line bg-raised px-3 py-2 text-sm outline-none placeholder:text-muted/60 focus:border-accent";

export function Notice({
  kind = "info",
  children,
}: {
  kind?: "info" | "error" | "ok";
  children: ReactNode;
}) {
  const tone = {
    info: "border-line bg-raised text-muted",
    error: "border-red-900/60 bg-red-950/40 text-red-300",
    ok: "border-emerald-900/60 bg-emerald-950/40 text-emerald-300",
  }[kind];
  return (
    <div className={`rounded-lg border px-3 py-2 text-xs ${tone}`}>{children}</div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-6 text-center text-xs text-muted">{children}</p>;
}

export function Spinner({ label }: { label?: string }) {
  return (
    <p className="py-6 text-center text-xs text-muted">
      <span className="mr-2 inline-block size-3 animate-spin rounded-full border-2 border-line border-t-accent align-[-1px]" />
      {label ?? "Loading…"}
    </p>
  );
}

export function when(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return date.toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}
