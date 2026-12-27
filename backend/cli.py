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

from app.core.profile_store import ProfileError, load_profile
from app.pipeline.run import ApplicationPackage, run_pipeline

app = typer.Typer(add_completion=False, help="Turn a job post into a reviewed application draft.")
console = Console()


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


if __name__ == "__main__":
    app()
