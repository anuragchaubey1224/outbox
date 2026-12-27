"""Step 2 — make sure the address we are about to email actually exists.

Everything here is deterministic. The model's reading of an address is a hypothesis;
this module is what turns it into something safe to send to.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from app.schemas.job_post import ExtractedEmail, JobPost

log = logging.getLogger(__name__)

# Deliberately strict: we would rather flag a legal-but-weird address for a human than
# silently send into the void.
EMAIL_RE = re.compile(
    r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?\.[A-Za-z]{2,}$"
)

# Pairs that OCR and low-resolution screenshots routinely swap, both directions.
_CONFUSIONS: list[tuple[str, str]] = [
    ("rn", "m"), ("m", "rn"),
    ("l", "i"), ("i", "l"), ("l", "1"), ("1", "l"),
    ("0", "o"), ("o", "0"),
    ("cl", "d"), ("d", "cl"),
    ("vv", "w"), ("w", "vv"),
    ("5", "s"), ("s", "5"),
    ("8", "b"), ("b", "8"),
]

FREE_MAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.in", "outlook.com",
    "hotmail.com", "live.com", "proton.me", "protonmail.com", "icloud.com",
    "rediffmail.com", "zoho.com", "zohomail.com",
}

ROLE_PREFIXES = {
    "hr", "careers", "career", "jobs", "job", "hiring", "recruitment", "recruiting",
    "talent", "apply", "applications", "resume", "resumes", "cv", "people", "info",
    "contact", "admin", "team",
}


@dataclass
class EmailVerdict:
    email: str
    normalized: str
    syntax_ok: bool
    domain_resolves: bool | None  # None when DNS could not be checked
    likely_ocr_error: bool
    suggested_correction: str | None
    needs_confirmation: bool
    notes: list[str] = field(default_factory=list)

    @property
    def sendable(self) -> bool:
        """Safe to put in the To: field at all. Confirmation is handled separately."""
        return self.syntax_ok and not self.likely_ocr_error and self.domain_resolves is not False


@dataclass
class ValidationReport:
    primary: EmailVerdict | None
    all_verdicts: list[EmailVerdict] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def can_proceed(self) -> bool:
        return not self.blockers and self.primary is not None and self.primary.sendable


def _domain_resolves(domain: str) -> bool | None:
    """True / False / None (could not check — offline, timeout, no resolver).

    None is meaningfully different from False: we must not block a send just because
    the laptop has no network.
    """
    try:
        import dns.resolver  # type: ignore[import-untyped]
        from dns.exception import DNSException  # type: ignore[import-untyped]
    except ImportError:
        log.warning("dnspython not installed; skipping MX check")
        return None

    for record in ("MX", "A"):
        try:
            answers = dns.resolver.resolve(domain, record, lifetime=4.0)
            if answers:
                return True
        except dns.resolver.NXDOMAIN:
            return False
        except dns.resolver.NoAnswer:
            continue
        except (DNSException, Exception) as exc:  # noqa: BLE001 - resolver raises widely
            log.debug("DNS %s lookup for %s failed: %s", record, domain, exc)
            return None
    return False


def _confusable_variants(local: str, domain: str, limit: int = 40) -> list[str]:
    """Addresses one plausible OCR slip away from this one.

    Only the domain is varied: a wrong local part bounces visibly, a wrong domain can
    land in a stranger's inbox or nowhere at all.
    """
    variants: set[str] = set()
    for wrong, right in _CONFUSIONS:
        start = 0
        # Replace each occurrence independently, not just the first.
        while (idx := domain.find(wrong, start)) != -1:
            swapped = domain[:idx] + right + domain[idx + len(wrong):]
            if swapped != domain:
                variants.add(f"{local}@{swapped}")
            start = idx + 1
    return sorted(variants)[:limit]


def validate_email(found: ExtractedEmail) -> EmailVerdict:
    raw = found.email.strip().strip(".,;:()<>[]\"'")
    normalized = raw.lower()
    notes: list[str] = []

    syntax_ok = bool(EMAIL_RE.match(raw))
    if not syntax_ok:
        return EmailVerdict(
            email=raw,
            normalized=normalized,
            syntax_ok=False,
            domain_resolves=None,
            likely_ocr_error=True,
            suggested_correction=None,
            needs_confirmation=True,
            notes=[f"'{raw}' is not a valid email address — most likely a misread screenshot."],
        )

    local, domain = normalized.split("@", 1)
    resolves = _domain_resolves(domain)

    likely_ocr_error = False
    suggestion: str | None = None

    if resolves is False:
        likely_ocr_error = True
        notes.append(f"Domain '{domain}' does not resolve — nothing would be delivered.")
        for variant in _confusable_variants(local, domain):
            v_domain = variant.split("@", 1)[1]
            if _domain_resolves(v_domain) is True:
                suggestion = variant
                notes.append(
                    f"'{v_domain}' does resolve — the screenshot was probably read wrong. "
                    f"Did you mean {variant}?"
                )
                break

    if found.source == "inferred":
        notes.append(
            "The model reconstructed this address rather than reading it outright. "
            "Check it against the post before sending."
        )

    if domain in FREE_MAIL_DOMAINS:
        notes.append(
            f"Personal mailbox ({domain}), not a company domain. Normal for recruiters "
            "posting on LinkedIn, but worth a glance."
        )

    if local.split("+")[0].split(".")[0] in ROLE_PREFIXES:
        notes.append(f"Shared inbox ('{local}@'). Expect slower, more templated handling.")

    needs_confirmation = found.source == "inferred" or likely_ocr_error

    return EmailVerdict(
        email=raw,
        normalized=normalized,
        syntax_ok=True,
        domain_resolves=resolves,
        likely_ocr_error=likely_ocr_error,
        suggested_correction=suggestion,
        needs_confirmation=needs_confirmation,
        notes=notes,
    )


def validate(post: JobPost, *, min_confidence: float = 0.7) -> ValidationReport:
    """Turn an extraction into a go / no-go decision with reasons."""
    report = ValidationReport(primary=None)

    if not post.is_job_post:
        report.blockers.append(
            post.not_a_job_post_reason or "This does not look like a job post."
        )
        return report

    if post.application_channel == "form" and post.apply_url and not post.emails:
        report.blockers.append(
            f"This one is a form, not an email: {post.apply_url} — open it yourself."
        )
        return report

    if post.application_channel == "dm":
        report.blockers.append(
            "The post asks for a LinkedIn DM, not an email. Nothing to send from here."
        )
        return report

    if not post.emails:
        report.blockers.append("No email address found in the post.")
        return report

    report.all_verdicts = [validate_email(e) for e in post.emails]

    # Prefer an address the post actually points at for applications.
    def rank(pair: tuple[int, EmailVerdict]) -> tuple[int, int, int]:
        idx, verdict = pair
        source = post.emails[idx]
        purpose = (source.purpose or "").lower()
        applies = any(w in purpose for w in ("resume", "cv", "apply", "application", "send"))
        return (
            0 if verdict.sendable else 1,
            0 if source.source == "explicit" else 1,
            0 if applies else 1,
        )

    ordered = sorted(enumerate(report.all_verdicts), key=rank)
    report.primary = ordered[0][1]

    if not report.primary.sendable:
        report.blockers.append(
            f"Cannot send to {report.primary.email}: "
            + " ".join(report.primary.notes)
        )

    if post.confidence < min_confidence:
        report.warnings.append(
            f"Extraction confidence is {post.confidence:.2f} (threshold {min_confidence:.2f}). "
            "Read the fields below before approving."
        )

    for ambiguity in post.ambiguities:
        report.warnings.append(f"Flagged by extractor: {ambiguity}")

    for note in report.primary.notes:
        report.warnings.append(note)

    if len(report.all_verdicts) > 1:
        others = ", ".join(v.email for v in report.all_verdicts if v is not report.primary)
        report.warnings.append(f"Other addresses in the post (not used): {others}")

    return report
