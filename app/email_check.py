"""Free, self-built address check for lead import and pre-send (no paid service).

Four steps, all local or plain DNS:

1. Syntax & IDN/Punycode: a pragmatic RFC 5321/5322 subset (dot-atom local part,
   LDH domain labels, alphabetic or xn-- TLD, length limits). Internationalised
   domains are encoded via IDNA and Punycode labels are round-trip validated.
2. Domain: MX lookup via dnspython. Without an MX record the domain's A/AAAA
   record is the implicit mail host (RFC 5321 section 5.1), so the address is
   still deliverable but flagged ``no_mx``. A "null MX" (RFC 7505, ``MX 0 .``),
   sinkhole MX (``localhost``/``0.0.0.0``), or a non-existent domain means the
   domain accepts no mail. DNS timeouts and server failures are reported as
   ``unknown`` and never as invalid. Results are cached per domain.
3. Disposable & role flags: bundled community blocklist
   ``app/data/disposable_domains.txt`` (synced from disposable-email-domains on
   GitHub via ``scripts/update_disposable_domains.py``) and role addresses.
   Unmailable system/noreply role addresses (``noreply@``, ``no-reply@``,
   ``postmaster@``, ``abuse@``, ``mailer-daemon@``, ...) are hard-blocked as
   ``invalid``. Business role addresses (``info@``, ``kontakt@``) are ``risky``,
   and hiring addresses (``jobs@``, ``karriere@``, ``bewerbung@``) are ``valid``.
4. Typos: static typo map + Damerau-Levenshtein distance <= 1 against top DACH
   and global mail providers (``gmail.com``, ``gmx.de``, ``web.de``,
   ``t-online.de``, ``icloud.com``, ``outlook.com``, ``yahoo.com``,
   ``hotmail.com``, ``freenet.de``, ``posteo.de``, ``proton.me``, ...). Flagged
   ``typo_domain`` with ``suggestion`` (never auto-applied) and hard-blocked as
   ``invalid``.

Stored status (``Lead.email_check_status``):
  * ``invalid``   bad syntax/IDN, domain accepts no mail (NXDOMAIN / Null-MX /
                  neither MX nor A/AAAA), disposable domain, typo domain, or
                  hard-blocked role address (noreply/postmaster/abuse/daemon)
  * ``risky``     deliverable on paper but elevated bounce/complaint risk:
                  business role address (except hiring mailboxes like jobs@,
                  karriere@, bewerbung@), or no MX (A/AAAA fallback)
  * ``catch_all`` domain accepts every recipient (only known from an external
                  verification result; the free check cannot detect it, see
                  docs/email-precheck.md)
  * ``unknown``   DNS failed (timeout/SERVFAIL). Never treated as invalid.
  * ``valid``     none of the above

Policy at import (see ``EmailCheckResult.skip_reason``):
  * disposable domain                         -> skip, reported as ``disposable``
  * invalid (syntax, no mail, typo, blocked role) -> skip, reported as ``invalid``
  * business role address                     -> import, flagged ``role``
Policy at send time: app/send_precheck.py.

This module only does DNS lookups. It never connects to a mail server and
never sends anything.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from app.time import utcnow

log = logging.getLogger("quickly.email_check")

# ── statuses / flags ─────────────────────────────────────────────────────────
STATUS_VALID = "valid"
STATUS_INVALID = "invalid"
STATUS_UNKNOWN = "unknown"
STATUS_RISKY = "risky"
STATUS_CATCH_ALL = "catch_all"
# Statuses the "risky" policy (send / skip) applies to.
RISKY_STATUSES = frozenset({STATUS_RISKY, STATUS_CATCH_ALL})

FLAG_ROLE = "role"
FLAG_BLOCKED_ROLE = "blocked_role"  # noreply/postmaster/abuse/mailer-daemon -> hard-blocked (invalid)
FLAG_DISPOSABLE = "disposable"
FLAG_NO_MX = "no_mx"
FLAG_SYNTAX = "syntax"
FLAG_TYPO = "typo_domain"
FLAG_HIRING = "hiring"  # role mailbox that is WANTED for job applications (jobs@, karriere@ ...)

# Domain lookup outcomes
DOMAIN_MX = "mx"            # MX record(s) present
DOMAIN_A = "a"              # no MX, but A/AAAA present (implicit MX, RFC 5321)
DOMAIN_NONE = "none"        # NXDOMAIN, null MX, or neither MX nor A/AAAA
DOMAIN_UNKNOWN = "unknown"  # timeout / SERVFAIL / no nameservers / other error

DNS_TIMEOUT_SECONDS = 2.0      # per nameserver attempt
DNS_LIFETIME_SECONDS = 3.0     # total per query
DNS_CONCURRENCY = 20
CACHE_TTL_SECONDS = 6 * 3600
CACHE_TTL_UNKNOWN_SECONDS = 10 * 60
CACHE_MAX_ENTRIES = 20000

# ── syntax ───────────────────────────────────────────────────────────────────
_ATOM = r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+"
_LOCAL_RE = re.compile(rf"^{_ATOM}(?:\.{_ATOM})*$")
_LABEL_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_TLD_RE = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def _ascii_domain(domain: str) -> str | None:
    d = (domain or "").strip().lower()
    if not d or any(ch.isspace() or ord(ch) < 32 for ch in d):
        return None
    try:
        ascii_domain = d.encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        return None
    # Round-trip any Punycode (xn--) labels to catch malformed ACE strings.
    for lbl in ascii_domain.split("."):
        if lbl.startswith("xn--"):
            if len(lbl) <= 4:
                return None
            try:
                lbl.encode("ascii").decode("idna")
            except (UnicodeError, ValueError):
                return None
    return ascii_domain


def split_email(email: str) -> tuple[str, str] | None:
    e = normalize_email(email)
    if e.count("@") != 1:
        return None
    local, domain = e.split("@")
    if not local or not domain:
        return None
    return local, domain


def is_valid_syntax(email: str) -> bool:
    e = normalize_email(email)
    if not e or len(e) > 254:
        return False
    parts = split_email(e)
    if parts is None:
        return False
    local, domain = parts
    if len(local) > 64 or not _LOCAL_RE.match(local):
        return False
    ascii_domain = _ascii_domain(domain)
    if not ascii_domain or len(ascii_domain) > 253:
        return False
    labels = ascii_domain.split(".")
    if len(labels) < 2:
        return False
    if not all(_LABEL_RE.match(lbl) for lbl in labels):
        return False
    return bool(_TLD_RE.match(labels[-1]))


# ── disposable / role ────────────────────────────────────────────────────────
_DISPOSABLE_FILE = Path(__file__).resolve().parent / "data" / "disposable_domains.txt"


@lru_cache(maxsize=1)
def disposable_domains() -> frozenset[str]:
    try:
        text = _DISPOSABLE_FILE.read_text(encoding="utf-8")
    except OSError:
        log.warning("disposable domain list missing: %s", _DISPOSABLE_FILE)
        return frozenset()
    out = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip().lower()
        if line:
            out.add(line)
    return frozenset(out)


def is_disposable_domain(domain: str) -> bool:
    d = (domain or "").strip().lower().rstrip(".")
    if not d:
        return False
    d = _ascii_domain(d) or d
    lst = disposable_domains()
    if d in lst:
        return True
    # subdomains of a listed domain (e.g. foo.mailinator.com)
    parts = d.split(".")
    return any(".".join(parts[i:]) in lst for i in range(1, len(parts) - 1))


# Role / function mailboxes (German + English).  Matched against the local part
# without "+tag", and also with "-", "_" and "." removed (no-reply == noreply).
ROLE_LOCAL_PARTS: frozenset[str] = frozenset(
    {
        # English
        "info", "information", "office", "sales", "support", "help", "helpdesk",
        "noreply", "donotreply", "dontreply", "admin", "administrator",
        "webmaster", "hostmaster", "postmaster", "abuse", "security", "mail",
        "email", "service", "services", "customerservice", "customercare",
        "hello", "team", "contact", "contactus", "enquiries", "enquiry",
        "inquiries", "inquiry", "marketing", "press", "media", "pr", "hr",
        "jobs", "careers", "career", "recruiting", "recruitment", "billing",
        "accounts", "accounting", "finance", "invoice", "invoices", "orders",
        "order", "shop", "store", "booking", "bookings", "reservations",
        "reception", "feedback", "newsletter", "news", "privacy", "legal",
        "compliance", "it", "tech", "technik", "dev", "devnull", "root",
        "mailerdaemon", "notifications", "notification", "alerts", "all",
        "everyone", "staff", "general", "partners", "partner", "events",
        "management", "board", "headoffice", "frontdesk", "welcome",
        "community", "social", "investor", "investors", "purchasing",
        "procurement", "logistics", "shipping", "returns", "service-desk",
        "servicedesk", "mailbox",
        # German
        "kontakt", "kontaktformular", "buchhaltung", "bewerbung",
        "bewerbungen", "karriere", "personal", "personalabteilung", "verwaltung",
        "vertrieb", "verkauf", "einkauf", "kundenservice", "kundendienst",
        "anfrage", "anfragen", "auftrag", "auftraege", "bestellung",
        "bestellungen", "rechnung", "rechnungen", "presse", "zentrale",
        "sekretariat", "empfang", "buero", "datenschutz", "impressum",
        "redaktion", "termine", "termin", "praxis", "kanzlei", "werkstatt",
        "service-team", "serviceteam", "geschaeftsfuehrung",
        "geschaeftsleitung", "post", "poststelle", "hallo", "willkommen",
        "ausbildung", "marketingabteilung", "lager", "versand",
        "reklamation", "mitglieder", "verein", "vorstand",
        "schule",
    }
)


def _role_key(local: str) -> str:
    base = local.split("+", 1)[0]
    return re.sub(r"[-_.]", "", base)


# Unmailable / bounce-trap / complaint-trap system role mailboxes.
# Hard-blocked as ``invalid`` regardless of ``email_precheck_risky_policy``.
BLOCKED_ROLE_LOCAL_PARTS: frozenset[str] = frozenset(
    {
        "noreply", "no-reply", "donotreply", "do-not-reply", "dontreply",
        "dont-reply", "postmaster", "abuse", "mailer-daemon", "mailerdaemon",
        "daemon", "bounce", "bounces", "devnull",
        "bitbucket", "bit-bucket", "autoreply", "auto-reply", "unattended",
        "nichtantworten", "nicht-antworten", "keineantwort", "keine-antwort",
    }
)
_BLOCKED_ROLE_KEYS = frozenset(re.sub(r"[-_.]", "", r) for r in BLOCKED_ROLE_LOCAL_PARTS)

_ROLE_KEYS = frozenset(re.sub(r"[-_.]", "", r) for r in ROLE_LOCAL_PARTS) | _BLOCKED_ROLE_KEYS


def is_blocked_role_address(email_or_local: str) -> bool:
    s = normalize_email(email_or_local)
    local = s.split("@", 1)[0] if "@" in s else s
    if not local:
        return False
    if local.split("+", 1)[0] in BLOCKED_ROLE_LOCAL_PARTS:
        return True
    return _role_key(local) in _BLOCKED_ROLE_KEYS


def is_role_address(email_or_local: str) -> bool:
    s = normalize_email(email_or_local)
    local = s.split("@", 1)[0] if "@" in s else s
    if not local:
        return False
    base = local.split("+", 1)[0]
    if base in ROLE_LOCAL_PARTS or base in BLOCKED_ROLE_LOCAL_PARTS:
        return True
    return _role_key(local) in _ROLE_KEYS


# Hiring mailboxes are the target of initiative applications: still flagged
# ``role`` (so counts stay comparable) but additionally ``hiring`` and never risky.
HIRING_LOCAL_PARTS: frozenset[str] = frozenset(
    {
        "jobs", "job", "karriere", "karrieren", "bewerbung", "bewerbungen",
        "career", "careers", "recruiting", "recruitment", "recruit", "hr",
        "personal", "personalabteilung", "ausbildung", "stellen", "stellenangebote",
        "talent", "talents", "humanresources", "application", "applications",
        "apply", "bewerber",
    }
)
_HIRING_KEYS = frozenset(re.sub(r"[-_.]", "", r) for r in HIRING_LOCAL_PARTS)


def is_hiring_address(email_or_local: str) -> bool:
    s = normalize_email(email_or_local)
    local = s.split("@", 1)[0] if "@" in s else s
    if not local:
        return False
    return local.split("+", 1)[0] in HIRING_LOCAL_PARTS or _role_key(local) in _HIRING_KEYS


# Real major global / DACH mail providers and legitimate near-neighbor domains
# that must NEVER be flagged as typos by Levenshtein distance matching.
KNOWN_VALID_DOMAINS: frozenset[str] = frozenset(
    {
        "gmail.com", "googlemail.com",
        "gmx.de", "gmx.net", "gmx.at", "gmx.ch", "gmx.com", "gmx.org", "gmx.eu",
        "gmx.info", "gmx.biz", "gmx.es", "gmx.fr", "gmx.co.uk", "gmx.us", "gmx.li",
        "web.de", "t-online.de", "t-online.com",
        "icloud.com", "me.com", "mac.com",
        "outlook.com", "outlook.de", "outlook.at", "outlook.ch", "outlook.fr",
        "outlook.es", "outlook.it", "outlook.co.uk",
        "hotmail.com", "hotmail.de", "hotmail.at", "hotmail.ch", "hotmail.fr",
        "hotmail.co.uk",
        "live.com", "live.de", "live.at", "live.ch", "msn.com",
        "yahoo.com", "yahoo.de", "yahoo.at", "yahoo.ch", "yahoo.fr", "yahoo.co.uk",
        "ymail.com",
        "freenet.de",
        "posteo.de", "posteo.net", "posteo.at", "posteo.ch", "posteo.org",
        "posteo.eu", "posteo.be", "posteo.se", "posteo.me", "posteo.nl",
        "posteo.es", "posteo.fr", "posteo.it", "posteo.co.uk",
        "proton.me", "proton.de", "protonmail.com", "protonmail.ch", "pm.me",
        "aol.com", "aol.de", "online.de", "arcor.de", "vodafone.de", "telekom.de",
        "mail.de", "1und1.de", "ionos.de", "strato.de", "mailbox.org",
        "tutanota.com", "tuta.io", "tuta.com", "fastmail.com", "zoho.com",
        "zohomail.eu", "bluewin.ch", "aon.at", "chello.at", "magenta.de",
        "email.com", "email.de", "ok.de",
        # Legitimate non-provider domains within edit distance 1 of providers
        "poster.de", "posten.de", "wahoo.com", "ucloud.com", "ecloud.com",
        "photon.me", "qmail.com",
    }
)

# Top DACH + global providers checked with Damerau-Levenshtein distance <= 1.
# Long distinctive providers (>= 5 char SLD) allow any 1-edit (insert/delete/sub/transpose)
# on the SLD; short 3-char SLDs (gmx, web) only allow transposition/insertion on SLD
# to avoid false positives on unrelated real 3-letter German business domains (e.g. bmx.de).
TOP_PROVIDER_DOMAINS: tuple[str, ...] = (
    "gmail.com",
    "googlemail.com",
    "gmx.de",
    "gmx.net",
    "web.de",
    "t-online.de",
    "icloud.com",
    "outlook.com",
    "outlook.de",
    "yahoo.com",
    "yahoo.de",
    "hotmail.com",
    "hotmail.de",
    "freenet.de",
    "posteo.de",
    "proton.me",
    "protonmail.com",
)

# Real active ccTLDs/gTLDs excluded from same-SLD TLD fuzzy matching so valid
# regional variants (e.g. outlook.be, hotmail.se, web.com) are not false-flagged.
# Notorious typo TLDs (.co, .cm, .om, .ne, .et, .con, .cmo, .dee, .ed, .fe, ...)
# are intentionally NOT in this set and ARE caught.
_SAFE_ALT_TLDS: frozenset[str] = frozenset(
    {
        "at", "ch", "de", "eu", "fr", "es", "it", "nl", "be", "se", "dk",
        "ie", "uk", "pl", "cz", "no", "fi", "pt", "com", "net", "org", "io",
        "info", "biz",
    }
)

# Mistyped freemail / big-provider domains -> intended domain.
# Static table covers common multi-edit / special typos; dynamic Damerau-Levenshtein <= 1
# catches remaining single-edit typos against TOP_PROVIDER_DOMAINS.
TYPO_DOMAINS: dict[str, str] = {
    # gmail
    "gmial.com": "gmail.com", "gmai.com": "gmail.com", "gmaill.com": "gmail.com",
    "gamil.com": "gmail.com", "gmali.com": "gmail.com", "gmail.co": "gmail.com",
    "gmail.con": "gmail.com", "gmail.cm": "gmail.com", "gmail.om": "gmail.com",
    "gnail.com": "gmail.com", "gmeil.com": "gmail.com", "gmail.cmo": "gmail.com",
    "gimail.com": "gmail.com", "gmailcom.com": "gmail.com", "googlemail.con": "googlemail.com",
    # gmx
    "gmx.dee": "gmx.de", "gmx.ed": "gmx.de", "gmx.d": "gmx.de", "gmx.con": "gmx.de",
    "gmx.co": "gmx.de", "gmxde.de": "gmx.de",
    "gmx.nett": "gmx.net", "gmx.ne": "gmx.net", "gmx.et": "gmx.net", "gxm.de": "gmx.de",
    "gmz.de": "gmx.de",
    # web.de
    "web.dee": "web.de", "web.d": "web.de", "web.ed": "web.de", "wbe.de": "web.de",
    "web.con": "web.de", "web.co": "web.de", "webde.de": "web.de",
    # t-online
    "t-onlien.de": "t-online.de", "t-oline.de": "t-online.de", "t-onine.de": "t-online.de",
    "tonline.de": "t-online.de", "t-online.dee": "t-online.de", "t-online.ed": "t-online.de",
    "t-online.con": "t-online.de",
    # hotmail / outlook / live
    "hotmial.com": "hotmail.com", "hotmai.com": "hotmail.com", "hotmal.com": "hotmail.com",
    "hotmail.con": "hotmail.com", "hotmail.co": "hotmail.com", "hotmil.com": "hotmail.com",
    "homail.com": "hotmail.com", "hotmail.dee": "hotmail.de", "hotmail.ed": "hotmail.de",
    "outlok.com": "outlook.com", "outloo.com": "outlook.com", "outlook.con": "outlook.com",
    "outlook.co": "outlook.com", "outlook.dee": "outlook.de", "outlook.ed": "outlook.de",
    "outllok.com": "outlook.com", "live.con": "live.com", "live.dee": "live.de",
    # yahoo
    "yahooo.com": "yahoo.com", "yaho.com": "yahoo.com", "yahoo.con": "yahoo.com",
    "yahoo.co": "yahoo.com", "yhoo.com": "yahoo.com", "yahou.com": "yahoo.com",
    "yahoo.dee": "yahoo.de", "yahho.com": "yahoo.com", "yaoo.com": "yahoo.com",
    # icloud / others
    "iclou.com": "icloud.com", "icloud.con": "icloud.com", "iclod.com": "icloud.com",
    "icoud.com": "icloud.com", "freenet.dee": "freenet.de", "freent.de": "freenet.de",
    "aol.con": "aol.com", "protonmail.con": "protonmail.com", "proton.con": "proton.me",
    "online.dee": "online.de", "arcor.dee": "arcor.de", "posteo.dee": "posteo.de",
    "mail.dee": "mail.de", "1und1.dee": "1und1.de",
}


def _damerau_levenshtein_is_1(a: str, b: str) -> bool:
    """Return True iff the optimal string alignment (Damerau-Levenshtein) distance is 1."""
    if a == b:
        return False
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diffs = [i for i in range(la) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        if len(diffs) == 2:
            i, j = diffs
            return j == i + 1 and a[i] == b[j] and a[j] == b[i]
        return False
    # Insertion or deletion of exactly 1 character
    short, long_ = (a, b) if la < lb else (b, a)
    i = j = 0
    skipped = False
    while i < len(short) and j < len(long_):
        if short[i] == long_[j]:
            i += 1
            j += 1
        elif not skipped:
            skipped = True
            j += 1
        else:
            return False
    return True


def _is_adjacent_transposition(a: str, b: str) -> bool:
    if len(a) != len(b) or a == b:
        return False
    diffs = [i for i in range(len(a)) if a[i] != b[i]]
    if len(diffs) != 2:
        return False
    i, j = diffs
    return j == i + 1 and a[i] == b[j] and a[j] == b[i]


def _is_single_insertion(candidate: str, target: str) -> bool:
    return len(candidate) == len(target) + 1 and _damerau_levenshtein_is_1(candidate, target)


def typo_correction(email_or_domain: str) -> str | None:
    """Corrected domain (``gmail.com``) for a typo domain, else None."""
    s = normalize_email(email_or_domain)
    domain = (s.rsplit("@", 1)[1] if "@" in s else s).rstrip(".")
    if not domain or domain in KNOWN_VALID_DOMAINS:
        return None
    static_hit = TYPO_DOMAINS.get(domain)
    if static_hit:
        return static_hit

    parts = domain.split(".")
    if len(parts) != 2:
        return None
    sld, tld = parts

    for target in TOP_PROVIDER_DOMAINS:
        t_sld, t_tld = target.split(".")
        # 1. Same TLD, typo in provider SLD
        if tld == t_tld:
            if len(t_sld) >= 5:
                if _damerau_levenshtein_is_1(sld, t_sld):
                    return target
            else:
                # Short 3-char providers (gmx, web): only transposition or extra char
                # so real unrelated 3-letter German domains (e.g. bmx.de, med.de) stay valid.
                if _is_adjacent_transposition(sld, t_sld) or _is_single_insertion(sld, t_sld):
                    return target
        # 2. Same provider SLD, typo in TLD (excluding known valid alt ccTLDs/gTLDs)
        elif sld == t_sld and tld not in _SAFE_ALT_TLDS and _damerau_levenshtein_is_1(tld, t_tld):
            return target
    return None


# ── DNS ──────────────────────────────────────────────────────────────────────
_cache: dict[str, tuple[str, float]] = {}


def clear_cache() -> None:
    _cache.clear()


async def _dns_lookup(domain: str) -> str:
    """Resolve the mail capability of ``domain``. Returns one of DOMAIN_*.

    Tests replace this function (no network in tests).
    """
    try:
        import dns.asyncresolver
        import dns.exception
        import dns.resolver
    except ImportError:  # pragma: no cover - dnspython is a hard dependency
        return DOMAIN_UNKNOWN

    resolver = dns.asyncresolver.Resolver()
    resolver.timeout = DNS_TIMEOUT_SECONDS
    resolver.lifetime = DNS_LIFETIME_SECONDS

    try:
        answer = await resolver.resolve(domain, "MX")
        hosts = [str(r.exchange).rstrip(".").lower() for r in answer]
        # RFC 7505 Null MX (MX 0 .) or sinkhole-only MX targets mean domain accepts no mail.
        if any(getattr(r, "preference", None) == 0 and str(r.exchange).rstrip(".") == "" for r in answer):
            return DOMAIN_NONE
        if hosts and all(h in ("", "localhost", "0.0.0.0", "127.0.0.1") for h in hosts):
            return DOMAIN_NONE
        return DOMAIN_MX
    except dns.resolver.NXDOMAIN:
        return DOMAIN_NONE
    except dns.resolver.NoAnswer:
        pass  # no MX: fall back to A/AAAA
    except (dns.exception.Timeout, dns.resolver.NoNameservers):
        return DOMAIN_UNKNOWN
    except Exception as exc:  # noqa: BLE001 - every other DNS problem is "unknown"
        log.debug("MX lookup failed for %s: %s", domain, exc)
        return DOMAIN_UNKNOWN

    for rtype in ("A", "AAAA"):
        try:
            await resolver.resolve(domain, rtype)
            return DOMAIN_A
        except dns.resolver.NXDOMAIN:
            return DOMAIN_NONE
        except dns.resolver.NoAnswer:
            continue
        except Exception as exc:  # noqa: BLE001
            log.debug("%s lookup failed for %s: %s", rtype, domain, exc)
            return DOMAIN_UNKNOWN
    return DOMAIN_NONE


async def check_domain(domain: str) -> str:
    """Cached domain lookup. Never raises."""
    d = (domain or "").strip().lower().rstrip(".")
    d = _ascii_domain(d) or d
    now = time.monotonic()
    hit = _cache.get(d)
    if hit and hit[1] > now:
        return hit[0]
    try:
        result = await _dns_lookup(d)
    except Exception as exc:  # noqa: BLE001
        log.debug("domain lookup crashed for %s: %s", d, exc)
        result = DOMAIN_UNKNOWN
    if result not in (DOMAIN_MX, DOMAIN_A, DOMAIN_NONE, DOMAIN_UNKNOWN):
        result = DOMAIN_UNKNOWN
    ttl = CACHE_TTL_UNKNOWN_SECONDS if result == DOMAIN_UNKNOWN else CACHE_TTL_SECONDS
    if len(_cache) >= CACHE_MAX_ENTRIES:
        _cache.clear()
    _cache[d] = (result, now + ttl)
    return result


# ── combined check ───────────────────────────────────────────────────────────
@dataclass
class EmailCheckResult:
    email: str
    status: str
    flags: list[str] = field(default_factory=list)
    reason: str = ""
    suggestion: str | None = None  # corrected address for typo domains

    @property
    def skip_reason(self) -> str | None:
        """Why the import policy skips this address (None = import)."""
        if FLAG_DISPOSABLE in self.flags:
            return "disposable"
        if self.status == STATUS_INVALID:
            return "invalid"
        return None

    def to_dict(self) -> dict:
        return {
            "email": self.email,
            "status": self.status,
            "flags": list(self.flags),
            "reason": self.reason,
            "suggestion": self.suggestion,
            "import": self.skip_reason is None,
        }


def _evaluate(email: str, domain_result: str | None) -> EmailCheckResult:
    e = normalize_email(email)
    if not is_valid_syntax(e):
        return EmailCheckResult(e, STATUS_INVALID, [FLAG_SYNTAX], "invalid syntax")
    local, domain = split_email(e)  # type: ignore[misc]
    flags: list[str] = []
    invalid_reasons: list[str] = []  # hard-blocked regardless of risky_policy
    risky: list[str] = []            # reasons that make the address "risky"
    suggestion: str | None = None
    if is_blocked_role_address(local):
        flags.append(FLAG_ROLE)
        flags.append(FLAG_BLOCKED_ROLE)
        invalid_reasons.append("blocked system/noreply role address")
    elif is_role_address(local):
        flags.append(FLAG_ROLE)
        if is_hiring_address(local):
            flags.append(FLAG_HIRING)  # wanted for applications: not risky
        else:
            risky.append("role address")
    if is_disposable_domain(domain):
        flags.append(FLAG_DISPOSABLE)
        invalid_reasons.append("disposable domain")
    fixed = typo_correction(domain)
    if fixed:
        flags.append(FLAG_TYPO)
        suggestion = f"{local}@{fixed}"
        invalid_reasons.append(f"probable typo, did you mean {suggestion}?")
    if domain_result == DOMAIN_NONE:
        flags.append(FLAG_NO_MX)
        invalid_reasons.append("domain accepts no mail (no MX, no A/AAAA)")
    elif domain_result == DOMAIN_A:
        flags.append(FLAG_NO_MX)
        risky.append("no MX record, A record fallback")
    if invalid_reasons:
        return EmailCheckResult(e, STATUS_INVALID, flags, "; ".join(invalid_reasons), suggestion)
    if risky:
        return EmailCheckResult(e, STATUS_RISKY, flags, "; ".join(risky), suggestion)
    if domain_result == DOMAIN_MX:
        return EmailCheckResult(e, STATUS_VALID, flags, "")
    return EmailCheckResult(e, STATUS_UNKNOWN, flags, "DNS lookup failed")


async def check_emails(emails: Iterable[str]) -> dict[str, EmailCheckResult]:
    """Check many addresses; one DNS lookup per distinct domain.

    Keys are the normalised (lowercased, stripped) addresses.
    """
    normed = []
    seen: set[str] = set()
    for raw in emails:
        e = normalize_email(raw)
        if e and e not in seen:
            seen.add(e)
            normed.append(e)

    domains: set[str] = set()
    for e in normed:
        if is_valid_syntax(e):
            domains.add(split_email(e)[1])  # type: ignore[index]

    sem = asyncio.Semaphore(DNS_CONCURRENCY)

    async def _one(d: str) -> tuple[str, str]:
        async with sem:
            return d, await check_domain(d)

    domain_results = dict(await asyncio.gather(*(_one(d) for d in sorted(domains))))

    out: dict[str, EmailCheckResult] = {}
    for e in normed:
        parts = split_email(e)
        dres = domain_results.get(parts[1]) if parts else None
        out[e] = _evaluate(e, dres)
    return out


async def check_email(email: str) -> EmailCheckResult:
    res = await check_emails([email])
    return res.get(normalize_email(email)) or _evaluate(email, None)


def apply_to_lead(lead, result: EmailCheckResult, now: datetime | None = None) -> None:
    """Persist a check result on a ``Lead`` row."""
    lead.email_check_status = result.status
    lead.email_check_flags = ",".join(result.flags) if result.flags else None
    lead.email_check_reason = (result.reason or None) and result.reason[:255]
    lead.email_check_suggestion = result.suggestion[:255] if result.suggestion else None
    lead.email_checked_at = now or utcnow()


def summarize(results: Iterable[EmailCheckResult]) -> dict:
    """Counts and addresses per category, for import responses."""
    buckets: dict[str, list[str]] = {
        "invalid": [], "disposable": [], "role": [], "blocked_role": [],
        "no_mx": [], "unknown": [], "risky": [], "typo_domain": [],
    }
    for r in results:
        if r.status == STATUS_INVALID and FLAG_DISPOSABLE not in r.flags:
            buckets["invalid"].append(r.email)
        if FLAG_DISPOSABLE in r.flags:
            buckets["disposable"].append(r.email)
        if FLAG_ROLE in r.flags:
            buckets["role"].append(r.email)
        if FLAG_BLOCKED_ROLE in r.flags:
            buckets["blocked_role"].append(r.email)
        if FLAG_NO_MX in r.flags:
            buckets["no_mx"].append(r.email)
        if r.status == STATUS_UNKNOWN:
            buckets["unknown"].append(r.email)
        if r.status in RISKY_STATUSES:
            buckets["risky"].append(r.email)
        if FLAG_TYPO in r.flags:
            buckets["typo_domain"].append(r.email)
    return {k: {"count": len(v), "emails": v} for k, v in buckets.items()}
