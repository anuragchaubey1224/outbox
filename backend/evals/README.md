# Eval cases

One JSON file per real post. The point is to catch a prompt change that quietly breaks an
edge case — extraction is where almost all the risk lives, so that is what this grades.

## Writing a case

```json
{
  "name": "short description",
  "image": "screenshots/post-01.png",
  "text": "…paste the post instead of an image…",
  "note": "optional hint, only if the post is genuinely ambiguous",
  "expect": {
    "is_job_post": true,
    "emails": ["careers@example.com"],
    "company": "Example",
    "role_title": "AI Engineer",
    "required_subject_line": "Application - AI Engineer - <Your Name>",
    "required_skills_contains": ["Python"],
    "confidence_at_least": 0.8
  }
}
```

Give either `image` (relative to the case file) or `text`. Only assert fields you actually
care about — every key you add is a thing that can fail for the wrong reason.

`*_contains` asserts that a list field includes these entries, without demanding the rest.

## Grading

`emails`, `is_job_post` and `required_subject_line` are **fatal**: getting them wrong
means an application goes nowhere or gets filtered out. Everything else is a quality miss.

```bash
uv run python cli.py eval                 # all cases
uv run python cli.py eval --only novalabs # substring filter
uv run python cli.py eval --verbose       # show every field, not only failures
```

## Getting real cases

Screenshot the next 20–30 posts you would have applied to, drop them in
`evals/cases/screenshots/`, and label what you *know* is true. Twenty real cases are worth
more than a hundred invented ones — the failures that matter are blurry crops, Hinglish
posts, two roles in one post, and addresses written as "careers [at] example [dot] com".

Screenshots are gitignored: they are other people's posts and may carry personal details.
