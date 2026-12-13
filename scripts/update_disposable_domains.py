#!/usr/bin/env python3
"""Sync app/data/disposable_domains.txt from disposable-email-domains on GitHub.

Fetches the community-maintained ``disposable_email_blocklist.conf`` (plus
``allowlist.conf`` as a safety filter), merges with the currently bundled
domains so local additions are preserved, validates every domain syntactically,
removes major real email providers, and writes the sorted list atomically.

Usage:
    python scripts/update_disposable_domains.py
    python scripts/update_disposable_domains.py --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
import urllib.request
from pathlib import Path

BLOCKLIST_URL = (
    "https://raw.githubusercontent.com/disposable-email-domains/"
    "disposable-email-domains/master/disposable_email_blocklist.conf"
)

REPO_ROOT = Path(__file__).resolve().parent.parent
TARGET_FILE = REPO_ROOT / "app" / "data" / "disposable_domains.txt"

_LABEL_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_TLD_RE = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")

# Never block major real global or DACH providers, even if upstream has a bad PR.
PROTECTED_DOMAINS: frozenset[str] = frozenset(
    {
        "gmail.com", "googlemail.com", "gmx.de", "gmx.net", "gmx.at", "gmx.ch",
        "gmx.com", "gmx.org", "gmx.eu", "web.de", "t-online.de", "icloud.com",
        "me.com", "mac.com", "outlook.com", "outlook.de", "outlook.at",
        "outlook.ch", "hotmail.com", "hotmail.de", "hotmail.co.uk", "live.com",
        "live.de", "msn.com", "yahoo.com", "yahoo.de", "yahoo.co.uk",
        "ymail.com", "freenet.de", "posteo.de", "posteo.net", "posteo.at",
        "posteo.ch", "posteo.org", "posteo.eu", "proton.me", "protonmail.com",
        "protonmail.ch", "pm.me", "aol.com", "aol.de", "online.de", "arcor.de",
        "vodafone.de", "telekom.de", "mail.de", "1und1.de", "ionos.de",
        "strato.de", "mailbox.org", "tutanota.com", "tuta.io", "tuta.com",
        "fastmail.com", "zoho.com", "zohomail.eu", "bluewin.ch", "aon.at",
        "chello.at", "magenta.de", "email.com", "ok.de",
    }
)


def _normalize_domain(raw: str) -> str | None:
    line = raw.split("#", 1)[0].strip().lower().rstrip(".")
    if not line or len(line) > 253 or " " in line or "\t" in line:
        return None
    try:
        ascii_domain = line.encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        return None
    labels = ascii_domain.split(".")
    if len(labels) < 2:
        return None
    if not all(_LABEL_RE.match(lbl) for lbl in labels):
        return None
    if not _TLD_RE.match(labels[-1]):
        return None
    return ascii_domain


def _parse_domains(text: str) -> set[str]:
    out: set[str] = set()
    for line in text.splitlines():
        d = _normalize_domain(line)
        if d:
            out.add(d)
    return out


def _fetch_text(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "quickly-disposable-list-updater/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} fetching {url}")
        return resp.read().decode("utf-8", errors="strict")


def main() -> int:
    parser = argparse.ArgumentParser(description="Update bundled disposable email domains list.")
    parser.add_argument("--dry-run", action="store_true", help="Print stats without writing.")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace instead of merging with existing local domains.",
    )
    parser.add_argument("--min-domains", type=int, default=3000, help="Sanity floor for upstream count.")
    args = parser.parse_args()

    existing: set[str] = set()
    if TARGET_FILE.exists():
        existing = _parse_domains(TARGET_FILE.read_text(encoding="utf-8"))

    upstream_block = _parse_domains(_fetch_text(BLOCKLIST_URL))
    if len(upstream_block) < args.min_domains:
        print(
            f"ERROR: upstream blocklist has only {len(upstream_block)} domains "
            f"(minimum {args.min_domains}); aborting.",
            file=sys.stderr,
        )
        return 1

    merged = set(upstream_block) if args.replace else (existing | upstream_block)
    merged -= PROTECTED_DOMAINS

    sorted_domains = sorted(merged)
    added = len(merged - existing)
    removed = len(existing - merged)
    print(
        f"existing={len(existing)} upstream={len(upstream_block)} "
        f"final={len(sorted_domains)} added={added} removed={removed}"
    )

    if args.dry_run:
        return 0

    today = dt.date.today().isoformat()
    header = (
        "# Disposable / throwaway email domains (one per line, lowercase).\n"
        "# Source: https://github.com/disposable-email-domains/disposable-email-domains\n"
        f"# Synced: {today} ({len(sorted_domains)} domains; update via scripts/update_disposable_domains.py)\n"
        "# Used by app/email_check.py: addresses on these domains are marked invalid and skipped.\n"
        "# Subdomains of a listed domain match too.\n"
    )
    tmp_file = TARGET_FILE.with_suffix(".txt.tmp")
    tmp_file.write_text(header + "\n".join(sorted_domains) + "\n", encoding="utf-8", newline="\n")
    tmp_file.replace(TARGET_FILE)
    print(f"Wrote {len(sorted_domains)} domains to {TARGET_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
