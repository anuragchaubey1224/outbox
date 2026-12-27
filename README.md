# outbox

Send a screenshot of a LinkedIn hiring post. outbox reads it, picks the right resume,
writes the email, fact-checks itself against your profile, and — once you approve — sends
it from your own Gmail and watches for the reply.

Three ways in: a Telegram bot, a web dashboard, and a CLI. All three drive the same
pipeline and the same database.

---

## Why it is built this way

The core is a **fixed pipeline, not an agent loop**. Every step is a single
structured-output call with a Pydantic schema, orchestrated by ordinary Python. A model
that picks its own tool calls is harder to test and harder to debug — and this thing
sends email under your name, where predictable beats clever.

```
screenshot / pasted text
      │
      ▼
 1. extract   vision → JobPost            Claude, structured output
 2. validate  syntax + MX + OCR guard     pure Python, no model
 3. match     choose resume variant       keyword score + Claude
 4. draft     subject, body, claim list   Claude
 5. guard     fact-check every claim      Python checks + Claude verifier
 6. approve   a human presses send        you
 7. send      SMTP with the PDF attached  pure Python
      │
      ▼
 8. poll      IMAP → match → classify → draft a response → notify
```

About **$0.03–0.04 per application** on `claude-opus-5-6` (four calls). Every run prints
what it actually spent. Your profile sits in a cached prompt prefix, so repeats pay about
5% on that part.

## What it refuses to do

| Risk | What stops it |
|---|---|
| OCR misreads the address (`rn`→`m`, `l`→`1`) and the application silently vanishes | `validate.py` checks the syntax, resolves the domain, and when that fails tries addresses one confusion-pair away. `careers@gmai1.com` is blocked with `gmail.com` suggested. |
| The model invents a skill, a number, or a project | The drafter must list every claim it makes in `claims_made`. A separate verifier rules each one `supported` / `partial` / `unsupported` against `profile.json`. Any unsupported claim blocks the send. |
| A dictated subject line is missed and the application is auto-filtered | `required_subject_line` is extracted verbatim, and the send is blocked if the draft's subject is missing its required words. |
| The same reshared post gets two applications | Every send is keyed on `sha256(recipient + company + role)`, unique per user. A second attempt inside `DEDUPE_WINDOW_DAYS` is refused and names the earlier one. |
| A bad day becomes a burst of near-identical mail | `MAX_SENDS_PER_DAY` counts real sends over a rolling 24 hours and refuses past the cap. |
| Telegram redelivers an update and the application goes out twice | The update id is claimed in the database before any work begins. |
| An address the model guessed rather than read | Flagged as `inferred` and always held for human confirmation. |
| A stolen database handing over someone's inbox | App passwords are Fernet-encrypted; the key lives only in the environment. |

## Setup

```bash
git clone https://github.com/anuragchaubey1224/outbox.git
cd outbox
git config core.hooksPath .githooks     # secret guard — do this first

cp .env.example .env                    # then fill it in
```

### Backend

```bash
cd backend
uv venv && uv pip install -e .

ant auth login   # or set ANTHROPIC_API_KEY
# ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart

uv run python cli.py keygen             # put the output in .env as ENCRYPTION_KEY

cp data/profile.example.json data/profile.json
# edit it — this is the only source of facts the drafter may use
# then put 2-4 resume PDFs in data/resumes/ and list them under "resumes"

uv run python cli.py profile-check
```

### Frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:3000, asks for the API_KEY from .env
```

## Use

### Draft without sending

```bash
uv run python cli.py try-post screenshot.png
uv run python cli.py try-post part1.png part2.png --note "the backend role, not the ML one"
uv run python cli.py try-post --text "We're hiring... mail resume to hr@acme.com"
uv run python cli.py try-post screenshot.png --say "mention I can start immediately"
```

### Send

```bash
uv run python cli.py mail-connect --address you@gmail.com   # verifies, then encrypts
uv run python cli.py mail-check                             # sign in, send nothing
uv run python cli.py send screenshot.png --dry-run          # real message, not sent
uv run python cli.py send screenshot.png                     # asks first
uv run python cli.py send screenshot.png --yes               # no prompt, once you trust it
```

`--dry-run` runs every gate and builds the real MIME message but writes no row, so a
rehearsal costs nothing against the daily cap and does not register as a duplicate.

**Before the first real send, mail yourself.** Use `--text` with a fake post containing
your own address. You will see exactly what a recruiter sees: subject, body, and the
attachment filename.

### Replies

```bash
uv run python cli.py check-replies --notify   # read the mailbox, push to Telegram
uv run python cli.py replies --pending        # what is still waiting on you
uv run python cli.py poll-once                # one pass of what the worker does
```

### History

```bash
uv run python cli.py log
uv run python cli.py stats
```

### Before changing a prompt

```bash
uv run python cli.py eval            # grade extraction against evals/cases/
uv run python cli.py eval --verbose  # show every field, not only failures
```

Getting the recipient, the is-it-a-job-post verdict, or a dictated subject line wrong is
graded **fatal** — those are the failures that make an application vanish. Everything else
is a quality miss. Run it before and after any edit to `prompts.py`.

### Server, bot and dashboard

```bash
uv run python cli.py serve --reload            # API + webhook + reply poller

# Telegram: create a bot with @BotFather, put the token in .env, then
uv run python cli.py telegram-info             # send /start to the bot first
uv run python cli.py telegram-link --chat-id 123456789
uv run python cli.py telegram-setup --url https://your-host
```

Linking is manual on purpose: the bot sends mail as whoever it is linked to, so
self-service linking would hand a stranger someone else's mailbox.

## Deploying

```bash
cp .env.example .env     # fill in ANTHROPIC_API_KEY, ENCRYPTION_KEY, API_KEY
docker compose up --build
```

Backend on `:8000`, dashboard on `:3000`, data in the `outbox-data` volume.

On a platform like Railway or Fly, deploy `backend/` as one service and `frontend/` as
another, then:

1. Set every variable from `.env.example` on the backend service. **`ENCRYPTION_KEY` must
   be set before the first mailbox is connected and must never change** — rotating it
   makes every stored app password unreadable.
2. Mount a volume at `/app/data`, or the database, profile and resumes vanish on each
   deploy.
3. Build the frontend with `NEXT_PUBLIC_API_BASE` pointing at the backend's public URL —
   Next bakes it into the bundle at build time.
4. Set `CORS_ORIGINS` on the backend to the dashboard's public URL.
5. Run `cli.py telegram-setup --url https://<backend-url>` once.

Keep the backend at **one replica** while `REPLY_POLL_MINUTES` is non-zero: the poller
runs in-process, so two replicas would check every mailbox twice. To scale out, set it to
`0` and run `cli.py poll-once` from a scheduler instead.

### Schema changes

There are no migrations yet — the schema still moves between phases. After pulling a
change that touches `app/db/models.py`:

```bash
uv run python cli.py reset-db --yes    # destroys your application history
```

Alembic arrives when the schema settles.

## Layout

```
backend/
  app/
    config.py              every tunable
    core/
      llm.py               the only code that talks to Claude
      crypto.py            Fernet for stored app passwords
      users.py             accounts, profiles, credentials
      profile_store.py     profile.json and the resume library
    schemas/               Pydantic models — these ARE the prompts
    pipeline/
      prompts.py           system prompts (cached prefix — keep byte-stable)
      extract.py  validate.py  match.py  draft.py  guard.py  run.py
      send.py              the guard chain and the only code that sends
      replies.py           IMAP polling, matching, classification
    mail/
      provider.py          transport seam — SMTP today, Gmail API later
      smtp_provider.py     SMTP, and the dry-run provider
      imap_reader.py       reading replies, stripping quoted history
      mime.py              the message that goes on the wire
    telegram/
      client.py  handlers.py  format.py  notifier.py
    api/
      main.py  deps.py  schemas.py  routes/
    db/
      models.py  session.py  repo.py
    worker.py              the periodic reply check
  cli.py
  data/                    gitignored — your profile, resumes, SQLite file
frontend/
  app/                     dashboard pages
  components/  lib/api.ts
```

## Security

This repository is public, so the guards are not optional.

- **Run `git config core.hooksPath .githooks` in every clone.** Git does not share hooks
  automatically, so a fresh clone has no protection until you do. The hook refuses any
  commit carrying a `.env`, your `profile.json`, a resume PDF, or a value shaped like an
  Anthropic key, Gmail app password, Fernet key, GitHub token or AWS key.
- `.env`, `data/profile.json`, `data/resumes/*.pdf` and `data/*.db` are gitignored.
- App passwords are stored Fernet-encrypted and never logged or returned by the API.
- The API refuses every request when `API_KEY` is unset, and the Telegram webhook refuses
  every delivery when `TELEGRAM_WEBHOOK_SECRET` is unset. Both fail closed by design.
- The backend container runs as an unprivileged user.

## Status

Working: extraction, validation, resume matching, drafting, fact-checking, sending,
duplicate and volume guards, reply polling and classification, the Telegram bot, the
dashboard, and Docker deployment.

Not done yet:

- **Real eval cases.** The harness is in place (`cli.py eval`, two example cases), but it
  needs 20–30 labelled real screenshots to be worth anything. See `backend/evals/README.md`.
- Alembic migrations.
- Album support in the bot — multi-screenshot posts only have their first image read.
- Real sign-in. One shared `API_KEY` guards the dashboard today.
- Gmail API OAuth behind `MailProvider`, for people who would rather not create an app
  password.
