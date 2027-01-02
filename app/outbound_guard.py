"""Hard block: no unsubscribe link, no tracking, no Quickly-domain URL in outgoing mail.

Since 2027-01-02 the Quickly app domain (``*.sslip.io``) is on a blocklist, so
any mail that links back to it is rejected by recipient servers.  This module
is the single source of truth for the block.  It is deliberately *not*
configurable: there is no flag, setting, env variable, API or UI field that
can switch it off.

Two layers use it:

* ``sanitize_outbound_body`` runs directly before the mail is handed to
  Gmail / Office 365 / SMTP (see ``app.sender``) and strips anything that is
  still left: unsubscribe footers and links, open pixels, click redirects
  (resolved back to the original URL when the mapping is known, otherwise the
  link is unwrapped), and every URL that points to a Quickly host.  Links the
  user wrote themselves are never touched.
* ``is_unsubscribe_placeholder`` lets the template renderer resolve
  ``{{unsubscribe_link}}``-style placeholders to an empty string.
"""
from __future__ import annotations

import html as _html
import os
import re
from typing import Callable, Iterable, Optional
from urllib.parse import urlparse

# --- constants that are intentionally hard-wired -----------------------------
TRACKING_ALLOWED = False          # open pixel / click redirect: never
UNSUBSCRIBE_ALLOWED = False       # footer link / List-Unsubscribe header: never

# Domains that must never appear in an outgoing mail.  ``.sslip.io`` is the
# blocklisted domain family; the configured BASE_URL hosts are added at runtime.
_STATIC_BLOCKED_SUFFIXES = ("sslip.io",)

_extra_hosts: set[str] = set()

_URL_CHARS = r"""[^\s<>"'\)\]]"""
_ANY_URL_RE = re.compile(r"https?://" + _URL_CHARS + "+", re.IGNORECASE)

# Quickly's own route shapes.  Tokens are url-safe random strings.
_OPEN_PATH_RE = re.compile(r"^/o/[A-Za-z0-9_\-]{8,}/?$")
_CLICK_PATH_RE = re.compile(r"^/c/([A-Za-z0-9_\-]{8,})/?$")
_UNSUB_PATH_RE = re.compile(r"^/u/[A-Za-z0-9_\-]{16,}/?$")

_UNSUB_WORDS_RE = re.compile(r"unsubscribe|abmelde|abmeldung|opt[-_ ]?out", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"^(?:un)?subscribe|unsub|abmeld|opt[_-]?out|optout", re.IGNORECASE)

_A_RE = re.compile(r"<a\b[^>]*>.*?</a\s*>", re.IGNORECASE | re.DOTALL)
_A_OPEN_RE = re.compile(r"<a\b([^>]*)>(.*?)</a\s*>", re.IGNORECASE | re.DOTALL)
_HREF_ATTR_RE = re.compile(r"""href\s*=\s*(["'])(.*?)\1""", re.IGNORECASE | re.DOTALL)
_IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)
_SRC_ATTR_RE = re.compile(r"""src\s*=\s*(["'])(.*?)\1""", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_WRAP_RE = re.compile(
    r"<(div|p|span|li|td)\b[^>]*>\s*(?:<br\s*/?>\s*)*</\1\s*>", re.IGNORECASE
)
_BR_RUN_RE = re.compile(r"(?:<br\s*/?>\s*){3,}", re.IGNORECASE)


# --- host handling -----------------------------------------------------------

def _host(url: str) -> str:
    try:
        return (urlparse(_html.unescape(url).strip()).hostname or "").lower()
    except ValueError:
        return ""


def register_blocked_host(value: Optional[str]) -> None:
    """Remember an additional Quickly host (e.g. an inbox tracking domain)."""
    if not value:
        return
    v = value.strip().lower()
    host = _host(v) if "://" in v else v.split("/")[0].split(":")[0]
    if host:
        _extra_hosts.add(host)


def blocked_hosts() -> set[str]:
    """Hosts that point at this Quickly instance (BASE_URL & friends)."""
    hosts = set(_extra_hosts)
    for name in ("BASE_URL", "TRACKING_BASE_URL", "PUBLIC_URL", "APP_URL"):
        h = _host(os.getenv(name, "") or "")
        if h:
            hosts.add(h)
    try:  # settings object may not be importable in isolated tests
        from app.settings_manager import settings as _s

        for attr in ("base_url", "tracking_base_url"):
            h = _host(getattr(_s, attr, "") or "")
            if h:
                hosts.add(h)
    except Exception:
        pass
    return hosts


def is_blocked_host(host: str, extra: Iterable[str] = ()) -> bool:
    host = (host or "").lower().rstrip(".")
    if not host:
        return False
    if host in blocked_hosts() or host in {h.lower() for h in extra}:
        return True
    return any(host == s or host.endswith("." + s) for s in _STATIC_BLOCKED_SUFFIXES)


def is_blocked_url(url: str, extra: Iterable[str] = ()) -> bool:
    return is_blocked_host(_host(url), extra)


def is_unsubscribe_placeholder(key: str) -> bool:
    """True for ``unsubscribe``, ``unsubscribe_url``, ``unsubscribe_link``, ``abmelden`` …"""
    return bool(_PLACEHOLDER_RE.match((key or "").strip()))


# --- classification of one URL ----------------------------------------------

def _path(url: str) -> str:
    try:
        return urlparse(_html.unescape(url).strip()).path or ""
    except ValueError:
        return ""


def _is_open_pixel_tag(tag: str, url: str, extra: Iterable[str]) -> bool:
    """Quickly open pixel: blocked host, or /o/<token> on a 1x1 image (custom tracking domain)."""
    if is_blocked_url(url, extra):
        return True
    one_px = re.search(r"""(?:width|height)\s*=\s*["']?1["']?(?:\s|/|>|px)""", tag, re.IGNORECASE)
    return bool(_OPEN_PATH_RE.match(_path(url))) and bool(one_px)


def _is_unsub_url(url: str, extra: Iterable[str]) -> bool:
    u = _html.unescape(url)
    if is_blocked_url(u, extra) and _UNSUB_PATH_RE.match(_path(u)):
        return True
    if _UNSUB_PATH_RE.match(_path(u)) and len(_path(u)) >= 40:
        return True  # custom tracking domain, unmistakable token shape
    return bool(re.search(r"unsubscribe|/abmelde", u, re.IGNORECASE)) and is_blocked_url(u, extra)


# --- HTML --------------------------------------------------------------------

def _strip_anchor_text(inner: str) -> str:
    return _html.unescape(_TAG_RE.sub("", inner)).strip()


def _sanitize_html(
    body: str, click_resolver: Optional[Callable[[str], Optional[str]]], extra: Iterable[str]
) -> str:
    def _img(m: re.Match) -> str:
        src = _SRC_ATTR_RE.search(m.group(0))
        if src and _is_open_pixel_tag(m.group(0), src.group(2), extra):
            return ""
        return m.group(0)

    body = _IMG_RE.sub(_img, body)

    def _anchor(m: re.Match) -> str:
        attrs, inner = m.group(1), m.group(2)
        href_m = _HREF_ATTR_RE.search(attrs)
        href = href_m.group(2) if href_m else ""
        text = _strip_anchor_text(inner)
        if _is_unsub_url(href, extra) or (
            _UNSUB_WORDS_RE.search(text) and (not href or is_blocked_url(href, extra) or _is_unsub_url(href, extra))
        ):
            return ""  # unsubscribe link: remove entirely
        if href and is_blocked_url(href, extra):
            click = _CLICK_PATH_RE.match(_path(href))
            target = click_resolver(click.group(1)) if (click and click_resolver) else None
            if target and not is_blocked_url(target, extra):
                new_attrs = attrs[: href_m.start(2)] + _html.escape(target, quote=True) + attrs[href_m.end(2):]
                return f"<a{new_attrs}>{inner}</a>"
            # unknown redirect target: unwrap, keep visible text unless it is a Quickly URL itself
            return "" if (not text or _ANY_URL_RE.fullmatch(text)) else inner
        if text and _ANY_URL_RE.fullmatch(text) and is_blocked_url(text, extra):
            return ""
        return m.group(0)

    body = _A_OPEN_RE.sub(_anchor, body)

    # Footer sentences that introduced the link ("Keine weiteren E-Mails erhalten: ")
    body = re.sub(
        r"(?:<(div|p|span)\b[^>]*>)?\s*Keine weiteren E-Mails erhalten:?\s*(?:</\1\s*>)?",
        "",
        body,
        flags=re.IGNORECASE,
    )
    body = _remove_bare_urls(body, extra, html_mode=True)
    for _ in range(3):
        new = _BLOCK_WRAP_RE.sub("", body)
        if new == body:
            break
        body = new
    return _BR_RUN_RE.sub("<br><br>", body)


# --- plain text --------------------------------------------------------------

def _remove_bare_urls(text: str, extra: Iterable[str], html_mode: bool = False) -> str:
    def _u(m: re.Match) -> str:
        url = m.group(0)
        stripped = url.rstrip(".,;:!?")
        trailing = url[len(stripped):]
        if is_blocked_url(stripped, extra) or _is_unsub_url(stripped, extra):
            return trailing if not html_mode else ""
        return url

    return _ANY_URL_RE.sub(_u, text)


def _sanitize_plain(
    body: str, click_resolver: Optional[Callable[[str], Optional[str]]], extra: Iterable[str]
) -> str:
    def _u(m: re.Match) -> str:
        url = m.group(0)
        stripped = url.rstrip(".,;:!?")
        trailing = url[len(stripped):]
        if is_blocked_url(stripped, extra) or _is_unsub_url(stripped, extra):
            click = _CLICK_PATH_RE.match(_path(stripped))
            target = click_resolver(click.group(1)) if (click and click_resolver) else None
            if target and not is_blocked_url(target, extra):
                return target + trailing
            return "\0REMOVED\0"
        return url

    lines: list[str] = []
    for line in body.split("\n"):
        new = _ANY_URL_RE.sub(_u, line)
        if "\0REMOVED\0" in new:
            remainder = new.replace("\0REMOVED\0", "").strip(" \t:-–—|<>()[]")
            # A line that only existed to carry the removed URL (or its label) is dropped.
            if not remainder or _UNSUB_WORDS_RE.search(remainder) or remainder.lower().startswith(
                "keine weiteren e-mails"
            ):
                continue
            new = new.replace("\0REMOVED\0", "").rstrip()
        elif re.match(r"^\s*Keine weiteren E-Mails erhalten:?\s*$", new, re.IGNORECASE):
            continue
        lines.append(new)
    out = "\n".join(lines)
    return re.sub(r"\n{4,}", "\n\n\n", out)


# --- public API --------------------------------------------------------------

def sanitize_outbound_body(
    body: str,
    is_html: Optional[bool] = None,
    *,
    click_resolver: Optional[Callable[[str], Optional[str]]] = None,
    extra_hosts: Iterable[str] = (),
) -> str:
    """Return *body* without unsubscribe links, tracking and Quickly-domain URLs.

    Idempotent; user-written links to foreign hosts stay byte-identical.
    *is_html* ``None`` auto-detects from the presence of tags.
    """
    if not body:
        return body
    extra = tuple(extra_hosts)
    if is_html is None:
        is_html = bool(re.search(r"<[a-zA-Z][^>]*>", body))
    if is_html:
        return _sanitize_html(body, click_resolver, extra)
    return _sanitize_plain(body, click_resolver, extra)


def sanitize_outbound_headers(headers: dict) -> dict:
    """Drop ``List-Unsubscribe`` / ``List-Unsubscribe-Post`` from a header mapping."""
    return {k: v for k, v in headers.items() if not k.lower().startswith("list-unsubscribe")}


def strip_unsubscribe_headers(msg) -> None:
    """Remove List-Unsubscribe* headers from an ``email.message.Message`` in place."""
    for name in ("List-Unsubscribe", "List-Unsubscribe-Post"):
        del msg[name]
