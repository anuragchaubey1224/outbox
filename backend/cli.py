"""Local driver for the pipeline. Nothing here sends mail — Phase 2 adds that.

    uv run python cli.py try screenshot.png
    uv run python cli.py try screenshot1.png screenshot2.png --note "second role in the post"
    uv run python cli.py try --text "We are hiring... mail hr@acme.com"
    uv run python cli.py profile-check
"""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from app.config import settings
from app.core import users as user_service
from app.core.crypto import CryptoNotConfigured, generate_key
from app.core.profile_store import ProfileError, load_profile
from app.db.models import User
from app.db.repo import recent_applications, recent_replies, stats
from app.db.session import db_session
from app.mail.provider import MailAuthError, MailError
from app.mail.smtp_provider import DryRunProvider, SMTPProvider
from app.pipeline.replies import poll_user
from app.pipeline.run import ApplicationPackage, run_pipeline
from app.pipeline.send import SendBlocked, SendDecision, send_application
from app.telegram.client import TelegramClient, TelegramError
from app.telegram.notifier import notify_all

app = typer.Typer(add_completion=False, help="Turn a job post into a reviewed application draft.")
console = Console()



def _local_user() -> User:
    """The user the CLI acts as, kept in step with data/profile.json.

    The file stays the source of truth locally; the row exists so the CLI, the bot and
    the dashboard all count sends and duplicates against the same person.

    Every command needs this, so the missing-profile case is handled once here — as a
    clean message and exit rather than a traceback.
    """
    try:
        profile = load_profile()
    except ProfileError as exc:
        console.print(f"[red]Profile problem:[/] {exc}")
        raise typer.Exit(1) from exc
    with db_session() as session:
        return user_service.upsert_from_profile(session, profile)


def _render_post(pkg: ApplicationPackage) -> None:
    post = pkg.post
    table = Table(show_header=False, box=None, padding=(0, 2, 0, 0))
    table.add_column(style="dim", no_wrap=True)
    table.add_column()

    table.add_row("company", post.company or "—")
    table.add_row("role", post.role_title or "—")
    table.add_row("seniority", post.seniority)
    table.add_row("location", f"{post.location or '—'} ({post.work_mode})")
    exp = (
        f"{post.min_experience_years or 0:g}–{post.max_experience_years:g} yrs"
        if post.max_experience_years
        else (f"{post.min_experience_years:g}+ yrs" if post.min_experience_years else "—")
    )
    table.add_row("experience", exp)
    table.add_row("channel", post.application_channel)
    table.add_row("required", ", ".join(post.required_skills) or "—")
    table.add_row("preferred", ", ".join(post.preferred_skills) or "—")
    if post.required_subject_line:
        table.add_row("[yellow]subject demanded[/]", post.required_subject_line)
    if post.deadline:
        table.add_row("deadline", post.deadline)
    table.add_row("confidence", f"{post.confidence:.2f}")
    console.print(Panel(table, title="[bold]Extracted post[/]", border_style="blue"))

    if post.explicit_instructions:
        console.print("[bold]Instructions in the post[/]")
        for item in post.explicit_instructions:
            console.print(f"  • {item}")
        console.print()


def _render_recipients(pkg: ApplicationPackage) -> None:
    table = Table(box=None, padding=(0, 2, 0, 0))
    table.add_column("address")
    table.add_column("source")
    table.add_column("dns")
    table.add_column("verdict")
    for verdict, found in zip(pkg.validation.all_verdicts, pkg.post.emails, strict=False):
        dns = {True: "[green]resolves[/]", False: "[red]no record[/]", None: "[dim]unchecked[/]"}[
            verdict.domain_resolves
        ]
        if not verdict.sendable:
            mark = "[red]unsafe[/]"
        elif verdict.needs_confirmation:
            mark = "[yellow]confirm first[/]"
        else:
            mark = "[green]ok[/]"
        is_primary = pkg.validation.primary is verdict
        label = f"[bold]{verdict.email}[/]" if is_primary else verdict.email
        table.add_row(label, found.source, dns, mark)
        if verdict.suggested_correction:
            table.add_row("", "", "", f"[yellow]suggest: {verdict.suggested_correction}[/]")
    console.print(Panel(table, title="[bold]Recipients[/]", border_style="blue"))


def _render_warnings(pkg: ApplicationPackage) -> None:
    if pkg.validation.warnings:
        console.print("[bold yellow]Check these[/]")
        for w in pkg.validation.warnings:
            console.print(f"  ! {w}")
        console.print()


def _render_draft(pkg: ApplicationPackage) -> None:
    assert pkg.draft and pkg.choice
    console.print(
        Panel(
            f"[dim]resume:[/] {pkg.choice.resume_id} "
            f"[dim]match:[/] {pkg.choice.match_score:.2f}\n"
            f"[dim]why:[/] {pkg.choice.reasoning}"
            + (f"\n[yellow]gaps:[/] {', '.join(pkg.choice.gaps)}" if pkg.choice.gaps else ""),
            title="[bold]Resume choice[/]",
            border_style="blue",
        )
    )
    to_addr = pkg.validation.primary.email if pkg.validation.primary else "?"
    console.print(
        Panel(
            f"[bold]Subject:[/] {pkg.draft.subject}\n\n{pkg.draft.body}",
            title=f"[bold]Draft → {to_addr}[/]",
            border_style="green",
        )
    )
    if pkg.attachment:
        console.print(f"[dim]attachment:[/] {pkg.attachment.name}\n")


def _render_guard(pkg: ApplicationPackage) -> None:
    report = pkg.guard_report
    if report is None:
        return
    if report.claim_verdicts:
        table = Table(box=None, padding=(0, 2, 0, 0))
        table.add_column("claim", max_width=64)
        table.add_column("verdict")
        colours = {"supported": "green", "partial": "yellow", "unsupported": "red"}
        for v in report.claim_verdicts:
            table.add_row(v.claim, f"[{colours[v.support]}]{v.support}[/]")
        console.print(Panel(table, title="[bold]Fact-check[/]", border_style="blue"))

    for issue in report.blocking:
        console.print(f"[bold red]BLOCK[/] [{issue.code}] {issue.message}")
    for issue in report.warnings:
        console.print(f"[yellow]warn[/]  [{issue.code}] {issue.message}")
    if report.blocking or report.warnings:
        console.print()


@app.command()
def try_post(
    images: list[Path] = typer.Argument(None, help="Screenshot path(s) of one post."),
    text: str = typer.Option(None, "--text", "-t", help="Paste the post text instead."),
    note: str = typer.Option(None, "--note", "-n", help="Context for the extractor."),
    instruction: str = typer.Option(
        None,
        "--say",
        "-s",
        help="Extra instruction for the drafter, e.g. 'mention I can start now'.",
    ),
) -> None:
    """Run the full pipeline and print the result. Sends nothing."""
    if not images and not text:
        console.print("[red]Give a screenshot path, or --text with the post text.[/]")
        raise typer.Exit(2)

    source: str | list[Path] = text if text else list(images)

    with console.status("[dim]reading the post…[/]"):
        try:
            pkg = run_pipeline(source, note=note, extra_instruction=instruction)
        except ProfileError as exc:
            console.print(f"[red]Profile problem:[/] {exc}")
            raise typer.Exit(1) from exc

    console.print()
    _render_post(pkg)

    if pkg.post.is_job_post:
        _render_recipients(pkg)
    _render_warnings(pkg)

    if pkg.stopped_at == "validate":
        console.print(
            Panel(pkg.stop_reason or "", title="[bold red]Stopped[/]", border_style="red")
        )
        console.print(f"[dim]cost: {pkg.spend.summary()}[/]")
        raise typer.Exit(0)

    _render_draft(pkg)
    _render_guard(pkg)

    if pkg.ready_to_send and not pkg.needs_confirmation:
        console.print("[bold green]✓ Clean. Sending is wired up in Phase 2.[/]")
    elif pkg.needs_confirmation:
        console.print("[bold yellow]⚠ Recipient needs your eyes before this can go out.[/]")
    else:
        console.print(f"[bold red]✗ Blocked:[/] {pkg.stop_reason}")

    console.print(f"\n[dim]cost: {pkg.spend.summary()}[/]")


@app.command()
def profile_check() -> None:
    """Validate data/profile.json and the resume library."""
    try:
        profile = load_profile()
    except ProfileError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1) from exc

    console.print(f"[green]✓[/] {profile.full_name} — {profile.headline}")
    console.print(
        f"  skills: {len(profile.skills)}  projects: {len(profile.projects)}  "
        f"experience: {len(profile.experience)}"
    )
    for variant in profile.resumes:
        console.print(f"  [dim]resume[/] {variant.id:<12} {variant.label:<28} {variant.filename}")
    missing = [f for f in ("linkedin_url", "github_url") if not getattr(profile, f)]
    if missing:
        console.print(
            "[yellow]  missing (the drafter has less to work with):[/] "
            + ", ".join(missing)
        )


def _confirm(decision: SendDecision, *, assume_yes: bool, dry_run: bool) -> bool:
    """The last gate. Everything automated has already passed."""
    if decision.notices:
        console.print("[bold]Before you decide[/]")
        for n in decision.notices:
            console.print(f"  • {n}")
        console.print()

    console.print(
        f"[dim]sent in the last 24h: {decision.sends_today}/{decision.cap}[/]"
    )

    if dry_run:
        console.print("[cyan]dry run — nothing will leave the machine[/]")
        return True
    if assume_yes:
        console.print("[yellow]--yes given, skipping the prompt[/]")
        return True
    if decision.needs_confirmation:
        console.print(
            "[bold yellow]The address was reconstructed rather than read outright. "
            "Compare it against the screenshot before answering.[/]"
        )
    return typer.confirm("Send this email?", default=False)


@app.command()
def send(
    images: list[Path] = typer.Argument(None, help="Screenshot path(s) of one post."),
    text: str = typer.Option(None, "--text", "-t", help="Paste the post text instead."),
    note: str = typer.Option(None, "--note", "-n", help="Context for the extractor."),
    instruction: str = typer.Option(None, "--say", "-s", help="Extra instruction for the drafter."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Build and show the real message, send nothing."
    ),
    assume_yes: bool = typer.Option(
        False, "--yes", "-y", help="Skip the confirmation prompt. Use once you trust it."
    ),
) -> None:
    """Draft an application and send it, after the guards and your confirmation."""
    if not images and not text:
        console.print("[red]Give a screenshot path, or --text with the post text.[/]")
        raise typer.Exit(2)

    provider = DryRunProvider() if dry_run else None
    if provider is None:
        try:
            provider = SMTPProvider()
        except MailAuthError as exc:
            console.print(f"[red]{exc}[/]")
            raise typer.Exit(1) from exc

    source: str | list[Path] = text if text else list(images)

    with console.status("[dim]reading the post…[/]"):
        try:
            pkg = run_pipeline(source, note=note, extra_instruction=instruction)
        except ProfileError as exc:
            console.print(f"[red]Profile problem:[/] {exc}")
            raise typer.Exit(1) from exc

    console.print()
    _render_post(pkg)
    if pkg.post.is_job_post:
        _render_recipients(pkg)
    _render_warnings(pkg)

    if pkg.stopped_at == "validate":
        console.print(
            Panel(pkg.stop_reason or "", title="[bold red]Stopped[/]", border_style="red")
        )
        raise typer.Exit(1)

    _render_draft(pkg)
    _render_guard(pkg)

    try:
        record = send_application(
            pkg,
            provider,
            confirm=lambda d: _confirm(d, assume_yes=assume_yes, dry_run=dry_run),
            dry_run=dry_run,
            user=_local_user(),
        )
    except SendBlocked as exc:
        console.print(Panel(str(exc), title="[bold red]Not sent[/]", border_style="red"))
        console.print(f"\n[dim]cost: {pkg.spend.summary()}[/]")
        raise typer.Exit(1) from exc
    except MailError as exc:
        console.print(Panel(str(exc), title="[bold red]Send failed[/]", border_style="red"))
        console.print(f"\n[dim]cost: {pkg.spend.summary()}[/]")
        raise typer.Exit(1) from exc

    if dry_run:
        raw = provider.last_message
        console.print(
            Panel(
                (raw.as_string()[:2400] + "\n…") if raw else "",
                title="[bold cyan]Message that would be sent[/]",
                border_style="cyan",
            )
        )
        console.print(
            "[cyan]Dry run: nothing was sent and no application was recorded, so this "
            "does not count against the daily cap or the duplicate check.[/]"
        )
    else:
        console.print(
            f"[bold green]✓ Sent[/] to {record.recipient_email}  "
            f"[dim](application #{record.id})[/]"
        )

    console.print(f"[dim]cost: {pkg.spend.summary()}[/]")


@app.command()
def mail_check() -> None:
    """Sign in to the mail server without sending anything."""
    try:
        provider = SMTPProvider()
    except MailAuthError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1) from exc

    console.print(f"[dim]connecting to {provider.host}:{provider.port} as {provider.address}…[/]")
    try:
        provider.check_credentials()
    except MailAuthError as exc:
        console.print(f"[red]Sign-in rejected:[/] {exc}")
        raise typer.Exit(1) from exc
    except MailError as exc:
        console.print(f"[red]Could not connect:[/] {exc}")
        raise typer.Exit(1) from exc
    console.print("[green]✓ Signed in. Mail is ready.[/]")


@app.command(name="log")
def show_log(limit: int = typer.Option(20, "--limit", "-l")) -> None:
    """Recent applications, newest first."""
    user = _local_user()
    with db_session() as session:
        rows = recent_applications(session, limit, user_id=user.id)
        if not rows:
            console.print("[dim]Nothing yet.[/]")
            return
        table = Table(box=None, padding=(0, 2, 0, 0))
        table.add_column("#", justify="right")
        table.add_column("when")
        table.add_column("status")
        table.add_column("company")
        table.add_column("role")
        table.add_column("to")
        colours = {"sent": "green", "failed": "red", "sending": "yellow", "drafted": "dim"}
        for r in rows:
            when = (r.sent_at or r.created_at).strftime("%d %b %H:%M")
            colour = colours.get(r.status, "white")
            table.add_row(
                str(r.id), when, f"[{colour}]{r.status}[/]",
                r.company or "—", r.role_title or "—", r.recipient_email,
            )
        console.print(table)


@app.command(name="stats")
def show_stats() -> None:
    """Totals, today's volume against the cap, and what it has cost."""
    user = _local_user()
    with db_session() as session:
        data = stats(session, user_id=user.id)
    console.print(f"applications : {data['total']}")
    for status, count in sorted(data["by_status"].items()):
        console.print(f"  {status:<10} {count}")
    console.print(f"last 24h     : {data['sent_last_24h']}/{data['daily_cap']}")
    console.print(f"model spend  : ${data['total_cost_usd']:.4f}")


@app.command()
def keygen() -> None:
    """Print a fresh ENCRYPTION_KEY for .env. Mail passwords are encrypted with it."""
    console.print(generate_key())
    console.print(
        "\n[dim]Put this in .env as ENCRYPTION_KEY. Do not commit it, and do not change "
        "it later — every password already stored was encrypted with this key.[/]"
    )


@app.command()
def mail_connect(
    address: str = typer.Option(..., "--address", "-a", help="The mailbox to send from."),
    app_password: str = typer.Option(
        ...,
        "--app-password",
        "-p",
        prompt="Gmail app password (16 characters, input hidden)",
        hide_input=True,
        help="Created at https://myaccount.google.com/apppasswords",
    ),
) -> None:
    """Store a mail app password for yourself, encrypted at rest."""
    try:
        provider = SMTPProvider(username=address, password=app_password.replace(" ", ""))
        console.print(f"[dim]signing in to {provider.host} as {address}…[/]")
        provider.check_credentials()
    except MailAuthError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1) from exc
    except MailError as exc:
        console.print(f"[red]Could not connect:[/] {exc}")
        raise typer.Exit(1) from exc

    profile = load_profile()
    try:
        with db_session() as session:
            user = user_service.upsert_from_profile(session, profile)
            user_service.set_mail_credentials(user, address, app_password)
    except CryptoNotConfigured as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1) from exc

    console.print(f"[green]✓ Mailbox connected for {profile.email}.[/] Password stored encrypted.")


@app.command()
def reset_db(
    confirm: bool = typer.Option(False, "--yes", help="Required. This deletes every record."),
) -> None:
    """Drop and recreate the local tables.

    The schema still moves between phases and there are no migrations yet, so this is
    how you catch up after a model change. It destroys your application history.
    """
    if not confirm:
        console.print("[red]Pass --yes. This deletes every application and send event.[/]")
        raise typer.Exit(2)
    from app.db.models import Base
    from app.db.session import get_engine

    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    console.print("[green]✓ Database reset.[/]")


_KIND_STYLE = {
    "interview_invite": "bold green",
    "assignment": "bold cyan",
    "interested_needs_info": "yellow",
    "rejection": "red",
    "auto_acknowledgement": "dim",
    "out_of_office": "dim",
    "not_about_application": "dim",
    "unclear": "white",
}


@app.command()
def check_replies(
    no_analysis: bool = typer.Option(
        False, "--no-analysis", help="Record replies without asking the model what they mean."
    ),
    notify: bool = typer.Option(
        False, "--notify", help="Also push anything new to the linked Telegram chat."
    ),
) -> None:
    """Read the mailbox for replies to applications you have sent."""
    user = _local_user()
    if not user.has_mail:
        console.print(
            "[red]No mailbox connected.[/] Run: "
            "[bold]uv run python cli.py mail-connect --address you@gmail.com[/]"
        )
        raise typer.Exit(1)

    with console.status("[dim]reading the mailbox…[/]"), db_session() as session:
        fresh = user_service.require(session, user.id)
        result = poll_user(session, fresh, analyse=not no_analysis)
        found = [
            (r.kind, r.urgency, r.summary, r.from_email, r.matched_by, r.suggested_reply)
            for r in result.new_replies
        ]

    console.print(
        f"[dim]{result.checked} message(s) in the window, {result.matched} matched an "
        f"application, {result.skipped_duplicates} already seen[/]"
    )
    for err in result.errors:
        console.print(f"[yellow]! {err}[/]")

    if not found:
        console.print("[dim]Nothing new.[/]")
    for kind, urgency, summary, sender, matched_by, suggested in found:
        style = _KIND_STYLE.get(kind, "white")
        weak = (
            "  [dim](matched by sender address, not threading)[/]"
            if matched_by == "sender"
            else ""
        )
        console.print(f"\n[{style}]{kind}[/] [dim]· {urgency} · {sender}[/]{weak}")
        console.print(f"  {summary}")
        if suggested:
            console.print(
                Panel(suggested, title="[bold]Suggested reply[/]", border_style="blue")
            )

    if notify:
        with db_session() as session:
            fresh = user_service.require(session, user.id)
            pushed = notify_all(session, [fresh])
        console.print(
            f"[dim]telegram: {pushed.sent} pushed, {pushed.suppressed} kept quiet[/]"
        )
        for err in pushed.errors:
            console.print(f"[yellow]! {err}[/]")

    if result.spend.calls:
        console.print(f"\n[dim]cost: {result.spend.summary()}[/]")


@app.command(name="replies")
def show_replies(
    limit: int = typer.Option(20, "--limit", "-l"),
    pending: bool = typer.Option(False, "--pending", help="Only ones you have not handled."),
) -> None:
    """Replies already recorded, newest first."""
    user = _local_user()
    with db_session() as session:
        rows = recent_replies(session, limit, user_id=user.id, unhandled_only=pending)
        if not rows:
            console.print("[dim]Nothing yet. Run check-replies first.[/]")
            return
        table = Table(box=None, padding=(0, 2, 0, 0))
        table.add_column("#", justify="right")
        table.add_column("when")
        table.add_column("kind")
        table.add_column("from")
        table.add_column("summary", max_width=52)
        table.add_column("todo")
        for r in rows:
            when = r.received_at.strftime("%d %b %H:%M") if r.received_at else "—"
            style = _KIND_STYLE.get(r.kind, "white")
            table.add_row(
                str(r.id), when, f"[{style}]{r.kind}[/]", r.from_email,
                r.summary or "—", "yes" if r.action_required and not r.handled else "",
            )
        console.print(table)


@app.command()
def telegram_link(
    chat_id: str = typer.Option(..., "--chat-id", help="The id the bot replied with."),
    email: str = typer.Option(
        None, "--email", help="Which account to link. Defaults to the local profile."
    ),
) -> None:
    """Bind a Telegram chat to an account.

    Done by hand on purpose: the bot sends mail as whoever it is linked to, so letting
    anyone link themselves would hand them someone else's mailbox.
    """
    with db_session() as session:
        if email:
            user = user_service.get_by_email(session, email)
            if user is None:
                console.print(f"[red]No account for {email}.[/]")
                raise typer.Exit(1)
        else:
            user = user_service.upsert_from_profile(session, load_profile())

        clash = user_service.get_by_telegram(session, chat_id)
        if clash is not None and clash.id != user.id:
            console.print(f"[red]Chat {chat_id} is already linked to {clash.email}.[/]")
            raise typer.Exit(1)

        user.telegram_chat_id = str(chat_id)
        console.print(f"[green]✓ Chat {chat_id} is now {user.email}.[/]")


@app.command()
def telegram_setup(
    url: str = typer.Option(
        None, "--url", help="Public HTTPS base, e.g. https://outbox.up.railway.app"
    ),
) -> None:
    """Point Telegram at this server's webhook."""
    base = (url or settings.public_base_url or "").rstrip("/")
    if not base:
        console.print("[red]Pass --url, or set PUBLIC_BASE_URL in .env.[/]")
        raise typer.Exit(2)
    if not base.startswith("https://"):
        console.print(
            "[red]Telegram only delivers to HTTPS. Use a tunnel or a deployed URL.[/]"
        )
        raise typer.Exit(2)
    if not settings.telegram_webhook_secret:
        console.print(
            "[red]TELEGRAM_WEBHOOK_SECRET is not set.[/] Without it the server refuses "
            "every delivery. Generate one:\n"
            "  python -c \"import secrets; print(secrets.token_urlsafe(32))\""
        )
        raise typer.Exit(2)

    try:
        bot = TelegramClient()
        me = bot.get_me()
        bot.set_webhook(
            f"{base}/telegram/webhook", secret_token=settings.telegram_webhook_secret
        )
    except TelegramError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1) from exc

    console.print(f"[green]✓ @{me.get('username')} will deliver to {base}/telegram/webhook[/]")


@app.command()
def telegram_info() -> None:
    """What Telegram currently thinks about this bot and its webhook."""
    try:
        bot = TelegramClient()
        me = bot.get_me()
        info = bot.webhook_info()
    except TelegramError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1) from exc

    console.print(f"bot            : @{me.get('username')} ({me.get('first_name')})")
    console.print(f"webhook        : {info.get('url') or '(none)'}")
    console.print(f"pending        : {info.get('pending_update_count', 0)}")
    console.print(f"secret set     : {bool(info.get('has_custom_certificate') is not None)}")
    if info.get("last_error_message"):
        console.print(f"[yellow]last error     : {info['last_error_message']}[/]")

    with db_session() as session:
        linked = [u for u in user_service.all_active(session) if u.telegram_chat_id]
    if linked:
        for u in linked:
            console.print(f"linked         : {u.telegram_chat_id} -> {u.email}")
    else:
        console.print("[yellow]linked         : nobody yet — send /start to the bot[/]")


@app.command()
def poll_once() -> None:
    """Run one reply check and notification pass — what the background worker does."""
    from app.worker import run_once

    result = run_once()
    if not result.get("users"):
        console.print("[dim]No account has a mailbox connected.[/]")
        return
    console.print(
        f"users={result['users']} checked={result.get('checked', 0)} "
        f"matched={result.get('matched', 0)} new={result.get('new', 0)} "
        f"notified={result.get('notified', 0)}"
    )


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
    reload: bool = typer.Option(False, "--reload"),
) -> None:
    """Start the API, the Telegram webhook and the reply poller."""
    import uvicorn

    uvicorn.run("app.api.main:app", host=host, port=port, reload=reload)


@app.command(name="eval")
def run_eval(
    only: str = typer.Option(None, "--only", help="Run cases whose name contains this."),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show passing fields too."),
) -> None:
    """Grade extraction against the labelled cases in evals/cases/.

    Run this before and after any change to prompts.py. A prompt edit that improves one
    post can quietly break another, and nothing else in the project would notice.
    """
    from app.evals.harness import load_cases, run_all

    cases = load_cases()
    if only:
        cases = [c for c in cases if only.lower() in c.name.lower()]
    if not cases:
        console.print(
            "[yellow]No cases.[/] Add labelled posts to backend/evals/cases/ — "
            "see evals/README.md."
        )
        raise typer.Exit(1)

    console.print(f"[dim]running {len(cases)} case(s)…[/]\n")
    results, spend = run_all(cases)

    passed = fatal = 0
    for result in results:
        if result.error:
            console.print(f"[red]ERROR[/]  {result.name}")
            console.print(f"       {result.error}")
            fatal += 1
            continue

        failures = [f for f in result.fields if not f.passed]
        if result.passed:
            passed += 1
            console.print(f"[green]pass [/]  {result.name}  [dim]{result.seconds:.1f}s[/]")
        elif result.fatal_failures:
            fatal += 1
            console.print(f"[bold red]FATAL[/]  {result.name}  [dim]{result.seconds:.1f}s[/]")
        else:
            console.print(f"[yellow]miss [/]  {result.name}  [dim]{result.seconds:.1f}s[/]")

        for f in result.fields if verbose else failures:
            colour = "green" if f.passed else ("bold red" if f.fatal else "yellow")
            console.print(f"[{colour}]{f.line()}[/]")

    total = len(results)
    console.print(
        f"\n[bold]{passed}/{total} clean[/]"
        + (f"  ·  [bold red]{fatal} with fatal failures[/]" if fatal else "")
    )
    if fatal:
        console.print(
            "[dim]Fatal means the recipient, the job-post verdict, or a dictated subject "
            "line was wrong — the application would vanish or be filtered out.[/]"
        )
    console.print(f"[dim]cost: {spend.summary()}[/]")

    if fatal:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
