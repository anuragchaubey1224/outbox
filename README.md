# outbox

Give it a screenshot of a LinkedIn hiring post. It reads the post, picks the right resume,
writes the email, fact-checks itself, and (from Phase 2) sends it from your own Gmail and
tracks the reply.

**Status: Phase 2 — drafts, guards and sending work. Reply tracking is next.**

---

## Why it is built this way

The core is a **fixed pipeline**, not an open-ended agent loop. Every step is a single
structured-output call with a Pydantic schema, orchestrated by ordinary Python. A model that
chooses its own tool calls is harder to test, harder to debug, and unpredictable — and this
thing sends email under your name. Predictable beats clever here.

```
screenshot/text
      │
      ▼
 1. extract   vision → JobPost            (Claude, structured output)
 2. validate  email syntax + MX + OCR guard (pure Python — no model)
 3. match     choose resume variant        (keyword score + Claude)
 4. draft     subject + body + claim list  (Claude)
 5. guard     fact-check every claim       (Python checks + Claude verifier)
 6. approve   a human presses send         (you)
 7. send      SMTP + PDF attachment        (Python — no model)
```

Three failure modes are designed against explicitly:

| Risk | Mitigation |
|---|---|
| OCR misreads the address (`rn`→`m`, `l`→`1`) and the application silently vanishes | `validate.py` checks syntax, resolves the domain, and when it fails, tries addresses one confusion-pair away. `careers@gmai1.com` is blocked with `gmail.com` suggested. |
| The model invents a skill or a number | The drafter must enumerate every claim it makes in `claims_made`. A separate verifier call rules each claim `supported` / `partial` / `unsupported` against `profile.json`. Any `unsupported` claim blocks the send. |
| A dictated subject line is missed and the application is auto-filtered | `required_subject_line` is extracted verbatim; `guard.py` blocks the send if the draft's subject does not contain its required tokens. |
| The same post is reshared, you apply twice, and it reads as spam | Every send is keyed on `sha256(recipient + company + role)` with a unique constraint. A second attempt inside `DEDUPE_WINDOW_DAYS` is refused and names the earlier application. |
| A bad day turns into a burst of near-identical mail | `MAX_SENDS_PER_DAY` is counted from actual sends in the last 24 hours and refuses past the cap. |

---

## Setup

```bash
git config core.hooksPath .githooks   # enables the secret guard — do this first

cd backend
uv venv && uv pip install -e .

# Credentials for the Claude API:
ant auth login   # or set ANTHROPIC_API_KEY
# ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart

cp ../.env.example ../.env          # then fill in what you need
cp data/profile.example.json data/profile.json
```

Edit `backend/data/profile.json` — this is the only source of facts the drafter may use.
Put 2–4 resume PDFs in `backend/data/resumes/` and list them under `resumes`, then:

```bash
uv run python cli.py profile-check
```

## Use

### Draft only — sends nothing

```bash
uv run python cli.py try-post screenshot.png
uv run python cli.py try-post part1.png part2.png --note "the backend role, not the ML one"
uv run python cli.py try-post --text "We're hiring... mail resume to hr@acme.com"
uv run python cli.py try-post screenshot.png --say "mention I can start immediately"
```

You get the extraction, the recipient verdict, the resume choice, the draft and the
fact-check — then decide.

### Send

Set `MAIL_ADDRESS` and `MAIL_APP_PASSWORD` in `.env` first. For Gmail that means turning on
2-Step Verification and creating a 16-character app password at
[myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) — your normal
Google password will not work over SMTP.

```bash
uv run python cli.py mail-check                    # sign in, send nothing
uv run python cli.py send screenshot.png --dry-run # build the real message, send nothing
uv run python cli.py send screenshot.png           # asks before it sends
uv run python cli.py send screenshot.png --yes     # skip the prompt, once you trust it
```

`--dry-run` runs every gate and builds the real MIME message, but writes no row — a
rehearsal does not consume the daily cap or register as a duplicate of the real send.

### History

```bash
uv run python cli.py log      # recent applications
uv run python cli.py stats    # volume against the cap, and what it has cost
```

## Cost

About **$0.03–0.04 per application** on `claude-opus-5-6` (4 calls: extract, match, draft,
verify). Every run prints its actual spend. The candidate profile sits in a cached prompt
prefix, so repeated runs pay ~5% on that portion.

To halve it, set `APPLY_MODEL=claude-sonnet-5-6` — extraction quality on blurry screenshots
is the thing that degrades, so re-run the eval set before trusting it.

## Layout

```
backend/
  app/
    config.py              all tunables
    core/llm.py            the only place that talks to Claude
    core/profile_store.py  profile + resume library loading
    schemas/               Pydantic models — these ARE the prompts
    pipeline/
      prompts.py           system prompts (cached prefix — keep byte-stable)
      extract.py  validate.py  match.py  draft.py  guard.py  run.py
      send.py              the guard chain and the only code that sends
    mail/
      provider.py          transport seam — SMTP today, Gmail API later
      smtp_provider.py     SMTP + dry run
      mime.py              the message that goes on the wire
    db/
      models.py  session.py  repo.py
  cli.py
  data/outbox.db           gitignored — SQLite, created on first run
  data/profile.json        gitignored — your real details
  data/resumes/            gitignored — your PDFs
  evals/cases/             labelled screenshots (Phase 1b)
frontend/                  Next.js dashboard (Phase 5)
```

## Roadmap

- [x] **Phase 1** — pipeline core + CLI
- [x] **Phase 2** — SMTP send with PDF attachment, dedupe, daily cap, send log
- [ ] **Phase 1b** — eval set: 20–30 real screenshots with expected extractions
- [ ] **Phase 3** — Telegram bot: forward a screenshot, approve with a button
- [ ] **Phase 4** — IMAP reply poller, reply classification, drafted responses
- [ ] **Phase 5** — Next.js dashboard: resume library, profile editor, application tracker
- [ ] **Phase 6** — multi-user, encrypted credentials, deploy

## Security notes

This repository is public, so the guards are not optional.

- **Run `git config core.hooksPath .githooks` in every clone.** Git does not share hooks
  automatically, so a fresh clone has no protection until you run it. The hook blocks any
  commit carrying a `.env`, your `profile.json`, a resume PDF, or anything shaped like an
  Anthropic key, Gmail app password, Fernet key, GitHub token or AWS key.
- `.env`, `data/profile.json` and `data/resumes/*.pdf` are gitignored. Keep it that way.
- Mail app passwords are stored encrypted (Fernet, `ENCRYPTION_KEY`) once Phase 2 lands —
  never in plaintext, never in the repo.
- `MAX_SENDS_PER_DAY` is a hard cap. Personal Gmail allows ~500/day; sending bursts of
  near-identical mail is how an address gets flagged.
