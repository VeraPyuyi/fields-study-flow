"""Unified public HTTPS URL validation and bypass-resistant secret scrubbing."""
from __future__ import annotations

import base64
from collections.abc import Iterable
import html
import ipaddress
import os
import re
import unicodedata
from typing import Any
from urllib.parse import SplitResult, unquote, unquote_plus, urlsplit, urlunsplit


class UnsafeUrlError(ValueError):
    """Raised when a URL violates protocol, host/IP, port, credential, path, or injection rules."""


SENSITIVE_FILTER_KEYS: frozenset[str] = frozenset(
    {
        "unpaywall_email",
        "youtube_api_key",
        "kaggle_username",
        "kaggle_key",
        "s2_api_key",
    }
)

SENSITIVE_QUERY_KEYS: frozenset[str] = frozenset(
    {
        "key",
        "api_key",
        "apikey",
        "token",
        "access_token",
        "email",
        "password",
        "secret",
    }
)

_EXTENDED_SENSITIVE_KEYS: frozenset[str] = (
    SENSITIVE_FILTER_KEYS
    | SENSITIVE_QUERY_KEYS
    | frozenset(
        {
            "refresh_token",
            "id_token",
            "auth",
            "auth_token",
            "authorization",
            "proxy_authorization",
            "passwd",
            "pwd",
            "client_secret",
            "session",
            "session_id",
            "sessionid",
            "sig",
            "signature",
            "x_api_key",
        }
    )
)
_COMPRESSED_SENSITIVE_KEYS: frozenset[str] = frozenset(k.replace("_", "") for k in _EXTENDED_SENSITIVE_KEYS)
_SENSITIVE_KEY_SUFFIXES = (
    "_key",
    "_apikey",
    "_token",
    "_secret",
    "_password",
    "_passwd",
    "_pwd",
    "_email",
    "_session",
    "_session_id",
    "_sessionid",
    "_authorization",
    "_kaggle_username",
)
_COMPACT_SENSITIVE_SUFFIXES = (
    "apikey",
    "token",
    "secret",
    "password",
    "passwd",
    "pwd",
    "email",
    "sessionid",
    "authorization",
    "kaggleusername",
)

_MAX_URL_LENGTH = 2048
_UNICODE_DOTS = "\u3002\uff0e\uff61\ufe52\u2024"
_DISALLOWED_HOST_CATEGORIES = frozenset({"Cf", "Cc", "Cs", "Co", "Cn", "Zs", "Zl", "Zp"})
_DISALLOWED_HOST_CODEPOINTS = frozenset({0x00AD, 0x034F, 0x180E, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF})
_ENCODED_SLASH_OR_NULL_RE = re.compile(r"%(?:2f|5c|00)", re.IGNORECASE)
_DOUBLE_ENCODED_SLASH_RE = re.compile(r"%(?:25)+2f", re.IGNORECASE)
_DOI_ENCODED_SLASH_HOSTS: frozenset[str] = frozenset({"doi.org", "dx.doi.org", "api.unpaywall.org"})
_NUMERIC_OR_HEX_LABEL_RE = re.compile(r"(?:0x[0-9a-f]+|\d+)", re.IGNORECASE)
_DNS_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_ENCODED_EQ_SPLIT_RE = re.compile(r"(?:=|%(?:25)*3d)", re.IGNORECASE)
_PARAM_DELIM_SPLIT_RE = re.compile(r"([&;?]|%(?:25)*(?:26|3b|3f|23))", re.IGNORECASE)
_EXISTING_REDACTED_RE = re.compile(r"\[REDACTED\]|%(?:25)*5bREDACTED%(?:25)*5d", re.IGNORECASE)

_AUTH_HEADER_SECRET_RE = re.compile(
    r"""(?i)((?:proxy-)?authorization(?:\\?['"])?\s*[:=]\s*(?:\\?['"])?\s*(?:basic|bearer|token)\s+)[^\s'"\\,;}\]>]+"""
)
_X_API_KEY_HEADER_RE = re.compile(
    r"""(?i)(x-api-key(?:\\?['"])?\s*[:=]\s*(?:\\?['"])?\s*)[^\s'"\\,;}\]>]+"""
)
_SENSITIVE_QUERY_PARAM_RE = re.compile(
    r"(?i)((?:[?&#;]|%(?:25)*3f|%(?:25)*26|%(?:25)*23|%(?:25)*3b)"
    r"(?:[A-Za-z0-9_.-]*(?:key|apikey|token|secret|password|passwd|pwd|email|authorization"
    r"|session(?:[-_.]?id)?|kaggle[-_.]?username)"
    r"|auth|session|sig|signature)"
    r"(?:=|%(?:25)*3d))[^&#;\s'\"<>\\}\]]+"
)

_HTML_ENTITY_ALT: dict[str, tuple[str, ...]] = {
    "&": ("&amp;", "&#38;", "&#x26;", "&#X26;"),
    "<": ("&lt;", "&#60;", "&#x3c;", "&#x3C;"),
    ">": ("&gt;", "&#62;", "&#x3e;", "&#x3E;"),
    '"': ("&quot;", "&#34;", "&#x22;"),
    "'": ("&#x27;", "&#X27;", "&#39;", "&apos;"),
}


def is_sensitive_key(key: Any) -> bool:
    """Return True if *key* (in snake_case, camelCase, kebab-case, compact, or percent-encoded form) names credentials."""
    if key is None:
        return False
    decoded = str(key).strip()
    for _ in range(4):
        nxt = unquote_plus(decoded)
        if nxt == decoded:
            break
        decoded = nxt
    decoded = decoded.strip()
    if not decoded:
        return False
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", decoded).lower()
    snake = re.sub(r"[-\s.]+", "_", snake).strip("_")
    compact = snake.replace("_", "")
    return (
        snake in _EXTENDED_SENSITIVE_KEYS
        or compact in _COMPRESSED_SENSITIVE_KEYS
        or snake.endswith(_SENSITIVE_KEY_SUFFIXES)
        or compact.endswith(_COMPACT_SENSITIVE_SUFFIXES)
    )


def _is_non_public_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        addr.is_loopback
        or addr.is_private
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
        or not addr.is_global
    )


def _reject_non_public_or_tunneled_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, label: str
) -> None:
    if _is_non_public_ip(ip_obj):
        raise UnsafeUrlError(f"non-public IP address is not permitted: {label}")
    for mapped_attr in ("ipv4_mapped", "sixtofour", "teredo"):
        mapped = getattr(ip_obj, mapped_attr, None)
        if isinstance(mapped, tuple):
            if any(_is_non_public_ip(part) for part in mapped):
                raise UnsafeUrlError(f"tunneled non-public IP address is not permitted: {label}")
        elif mapped is not None and _is_non_public_ip(mapped):
            raise UnsafeUrlError(f"mapped non-public IP address is not permitted: {label}")


def _canonicalize_and_validate_host(raw_host: str) -> str:
    if not raw_host:
        raise UnsafeUrlError("URL hostname is required")
    if any(ch in raw_host for ch in _UNICODE_DOTS):
        raise UnsafeUrlError("non-ASCII dot separator in hostname is not permitted")
    for ch in raw_host:
        if ord(ch) in _DISALLOWED_HOST_CODEPOINTS or unicodedata.category(ch) in _DISALLOWED_HOST_CATEGORIES:
            raise UnsafeUrlError("invisible, format, or control character in hostname is not permitted")

    norm_host = unicodedata.normalize("NFKC", raw_host)
    if any(ch.isspace() or ord(ch) <= 0x1F or ord(ch) == 0x7F for ch in norm_host):
        raise UnsafeUrlError("hostname contains whitespace or control characters")
    if any(ch in norm_host for ch in "/\\?#@[]<>") or (":" in norm_host and ":" not in raw_host):
        raise UnsafeUrlError("hostname contains unsafe compatibility delimiter characters")

    ip_candidate = norm_host.strip("[]")
    if "%" in ip_candidate:
        raise UnsafeUrlError("IPv6 zone identifiers are not permitted")

    if ":" in ip_candidate:
        if raw_host != norm_host:
            raise UnsafeUrlError("non-ASCII IPv6 literal is not permitted")
        try:
            ip_obj = ipaddress.ip_address(ip_candidate)
        except ValueError as exc:
            raise UnsafeUrlError("malformed IPv6 literal") from exc
        _reject_non_public_or_tunneled_ip(ip_obj, ip_candidate)
        return ip_candidate.lower()

    if raw_host.endswith("..") or norm_host.endswith(".."):
        raise UnsafeUrlError(f"invalid trailing dots in hostname: {raw_host}")
    raw_trimmed = raw_host[:-1] if raw_host.endswith(".") else raw_host
    norm_trimmed = norm_host[:-1] if norm_host.endswith(".") else norm_host
    if not raw_trimmed or not norm_trimmed:
        raise UnsafeUrlError("URL hostname is required")

    if (
        raw_trimmed != norm_trimmed
        or raw_trimmed != unicodedata.normalize("NFC", raw_trimmed)
        or raw_trimmed.lower() != raw_trimmed.casefold()
    ):
        raise UnsafeUrlError(f"compatibility or case-fold-divergent hostname is not permitted: {raw_host}")

    raw_labels = raw_trimmed.split(".")
    if any(not lbl for lbl in raw_labels):
        raise UnsafeUrlError(f"empty label in hostname: {raw_host}")

    ascii_labels: list[str] = []
    for lbl in raw_labels:
        lower_lbl = lbl.lower()
        if lower_lbl.startswith("xn--"):
            try:
                dec_lbl = lower_lbl.encode("ascii").decode("idna")
                re_enc = dec_lbl.encode("idna").decode("ascii").lower()
            except UnicodeError as exc:
                raise UnsafeUrlError(f"invalid Punycode hostname label: {lbl}") from exc
            if (
                dec_lbl == lower_lbl
                or re_enc != lower_lbl
                or dec_lbl != unicodedata.normalize("NFKC", dec_lbl)
                or dec_lbl.lower() != dec_lbl.casefold()
                or any(
                    ord(c) in _DISALLOWED_HOST_CODEPOINTS or unicodedata.category(c) in _DISALLOWED_HOST_CATEGORIES
                    for c in dec_lbl
                )
            ):
                raise UnsafeUrlError(f"non-canonical or spoofed Punycode hostname label: {lbl}")
            ascii_labels.append(lower_lbl)
            continue

        try:
            enc_lbl = lower_lbl.encode("idna").decode("ascii").lower()
            dec_lbl = enc_lbl.encode("ascii").decode("idna")
        except UnicodeError as exc:
            raise UnsafeUrlError(f"invalid IDNA hostname label: {lbl}") from exc
        if dec_lbl != lower_lbl:
            raise UnsafeUrlError(f"non-bijective IDNA hostname label is not permitted: {lbl}")
        if lbl.isascii():
            if enc_lbl != lower_lbl:
                raise UnsafeUrlError(f"ambiguous ASCII hostname label: {lbl}")
        else:
            if not enc_lbl.startswith("xn--"):
                raise UnsafeUrlError(f"non-ASCII label failed Punycode isolation: {lbl}")
        ascii_labels.append(enc_lbl)

    ascii_host = ".".join(ascii_labels)
    if not ascii_host or len(ascii_host) > 253:
        raise UnsafeUrlError(f"invalid hostname length: {raw_host}")
    if (
        ascii_host == "localhost"
        or ascii_host.endswith(".localhost")
        or ascii_host == "local"
        or ascii_host.endswith(".local")
    ):
        raise UnsafeUrlError(f"local hostname is not permitted: {ascii_host}")

    try:
        ip_obj = ipaddress.ip_address(ascii_host)
    except ValueError:
        if (
            len(ascii_labels) < 2
            or any(not _DNS_LABEL_RE.fullmatch(label) for label in ascii_labels)
            or _NUMERIC_OR_HEX_LABEL_RE.fullmatch(ascii_labels[-1])
        ):
            raise UnsafeUrlError(f"invalid or non-canonical public hostname: {ascii_host}") from None
        return ascii_host

    if raw_trimmed.lower() != ascii_host:
        raise UnsafeUrlError(f"non-ASCII IP literal is not permitted: {raw_host}")
    _reject_non_public_or_tunneled_ip(ip_obj, ascii_host)
    return ascii_host


def _require_balanced_parens(segment: str, context: str) -> None:
    depth = 0
    for ch in segment:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise UnsafeUrlError(f"URL {context} contains unmatched closing parenthesis")
    if depth != 0:
        raise UnsafeUrlError(f"URL {context} contains unmatched opening parenthesis")


def _validate_url_and_host(url: str) -> tuple[SplitResult, str]:
    if not isinstance(url, str):
        raise UnsafeUrlError("URL must be a string")
    if not url or len(url) > _MAX_URL_LENGTH:
        raise UnsafeUrlError("URL must be non-empty and at most 2048 characters")
    if "\\" in url or any(ord(ch) <= 0x1F or ord(ch) == 0x7F or ch.isspace() for ch in url):
        raise UnsafeUrlError("URL contains control characters, whitespace, or backslashes")
    if "%00" in url.lower():
        raise UnsafeUrlError("URL contains encoded null byte")

    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise UnsafeUrlError(f"malformed URL: {exc}") from exc

    if parsed.scheme.lower() != "https":
        raise UnsafeUrlError("only https:// URLs are permitted")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise UnsafeUrlError("embedded URL credentials are not permitted")
    if port not in {None, 443} or parsed.netloc.endswith(":"):
        raise UnsafeUrlError("only standard HTTPS port 443 is permitted")

    raw_netloc_host = parsed.netloc
    if raw_netloc_host.startswith("[") and "]" in raw_netloc_host:
        raw_netloc_host = raw_netloc_host[1 : raw_netloc_host.index("]")]
    elif ":" in raw_netloc_host:
        raw_netloc_host = raw_netloc_host.rsplit(":", 1)[0]
    ascii_host = _canonicalize_and_validate_host(raw_netloc_host)

    if any(ch in url for ch in "[]<>") or ")(" in url:
        raise UnsafeUrlError("URL contains unencoded Markdown link injection characters")
    _require_balanced_parens(url, "string")
    _require_balanced_parens(parsed.path, "path")
    if _ENCODED_EQ_SPLIT_RE.search(parsed.path):
        for token in _PARAM_DELIM_SPLIT_RE.split(parsed.path):
            if token and not _PARAM_DELIM_SPLIT_RE.fullmatch(token):
                _require_balanced_parens(token, "path parameter")
    if parsed.query:
        _require_balanced_parens(parsed.query, "query")
        for token in _PARAM_DELIM_SPLIT_RE.split(parsed.query):
            if token and not _PARAM_DELIM_SPLIT_RE.fullmatch(token):
                _require_balanced_parens(token, "query parameter")
    if parsed.fragment:
        _require_balanced_parens(parsed.fragment, "fragment")
        for token in _PARAM_DELIM_SPLIT_RE.split(parsed.fragment):
            if token and not _PARAM_DELIM_SPLIT_RE.fullmatch(token):
                _require_balanced_parens(token, "fragment parameter")

    check_path = parsed.path
    if (
        ascii_host in _DOI_ENCODED_SLASH_HOSTS
        and "%2f" in parsed.path.lower()
        and not _DOUBLE_ENCODED_SLASH_RE.search(parsed.path)
    ):
        if ascii_host == "api.unpaywall.org" and not parsed.path.startswith("/v2/"):
            raise UnsafeUrlError("encoded path separators (%2f/%5c/%00) are not permitted")
        check_path = re.sub(r"%2f", "/", parsed.path, flags=re.IGNORECASE)

    current_path = check_path
    for _ in range(6):
        if "//" in current_path or "\\" in current_path or "\x00" in current_path:
            raise UnsafeUrlError("empty '//' segments, backslashes, or null bytes are not permitted")
        if _ENCODED_SLASH_OR_NULL_RE.search(current_path):
            raise UnsafeUrlError("encoded path separators (%2f/%5c/%00) are not permitted")
        for segment in current_path.split("/"):
            if segment in {".", ".."}:
                raise UnsafeUrlError("dot path traversal segments ('.' or '..') are not permitted")
        next_path = unquote(current_path)
        if next_path == current_path:
            break
        current_path = next_path
    else:
        raise UnsafeUrlError("excessive nested percent-encoding in URL path is not permitted")

    return parsed, ascii_host


def validate_public_https_url(url: str) -> SplitResult:
    """Validate that *url* is a safe, credential-free public HTTPS URL on port 443."""
    parsed, _ = _validate_url_and_host(url)
    return parsed


def normalized_public_host(url: str) -> str:
    """Validate *url* as public HTTPS on port 443 and return its canonical ASCII hostname."""
    _, ascii_host = _validate_url_and_host(url)
    return ascii_host


def _is_question_delim(delim: str) -> bool:
    return delim == "?" or delim.lower().endswith("3f")


def _strip_delimited_params(raw_part: str, *, leading_path_allowed: bool = False) -> str:
    if not raw_part:
        return ""
    tokens = _PARAM_DELIM_SPLIT_RE.split(raw_part)
    # tokens alternates: [seg0, delim0, seg1, delim1, ..., segN]
    changed = False
    out_segments: list[tuple[str, str]] = []  # (preceding_delim, segment)
    for idx in range(0, len(tokens), 2):
        seg = tokens[idx]
        delim = tokens[idx - 1] if idx > 0 else ""
        if not seg:
            if delim:
                out_segments.append((delim, ""))
            continue
        if idx == 0 and leading_path_allowed and not _ENCODED_EQ_SPLIT_RE.search(seg):
            out_segments.append(("", seg))
            continue
        eq_m = _ENCODED_EQ_SPLIT_RE.search(seg)
        if eq_m and is_sensitive_key(seg[: eq_m.start()]):
            changed = True
            # If this dropped segment introduced a '?' / '%3F' group, carry '?' to next kept segment if needed
            if _is_question_delim(delim):
                out_segments.append((delim, "__DROP_Q__"))
            continue
        out_segments.append((delim, seg))

    if not changed:
        return raw_part

    rebuilt: list[str] = []
    pending_q: str | None = None
    for delim, seg in out_segments:
        if seg == "__DROP_Q__":
            pending_q = delim
            continue
        if seg == "" and delim:
            continue
        if pending_q is not None:
            rebuilt.append(pending_q + seg)
            pending_q = None
        elif not rebuilt:
            if leading_path_allowed and delim and _is_question_delim(delim):
                rebuilt.append(delim + seg)
            else:
                rebuilt.append(seg)
        else:
            rebuilt.append((delim or "&") + seg)
    return "".join(rebuilt)


def strip_sensitive_url_params(url: str) -> str:
    """Validate *url*, canonicalize hostname to ASCII/Punycode, strip sensitive path/query/fragment params, and re-validate."""
    parsed, ascii_host = _validate_url_and_host(url)
    netloc = f"{ascii_host}:443" if parsed.port == 443 else ascii_host
    clean_path = _strip_delimited_params(parsed.path, leading_path_allowed=True) if parsed.path else ""
    clean_query = _strip_delimited_params(parsed.query, leading_path_allowed=False) if parsed.query else ""
    clean_fragment = _strip_delimited_params(parsed.fragment, leading_path_allowed=True) if parsed.fragment else ""
    rebuilt = urlunsplit(("https", netloc, clean_path, clean_query, clean_fragment))
    validate_public_https_url(rebuilt)
    return rebuilt


def _strip_single_query_url_token(tok: str) -> str:
    if "://" not in tok:
        return tok
    try:
        return strip_sensitive_url_params(tok)
    except UnsafeUrlError:
        pass
    try:
        parsed = urlsplit(tok)
    except ValueError:
        return scrub_secrets(tok)
    clean_netloc = parsed.netloc.rsplit("@", 1)[-1] if "@" in parsed.netloc else parsed.netloc
    clean_path = _strip_delimited_params(parsed.path, leading_path_allowed=True) if parsed.path else ""
    clean_query = _strip_delimited_params(parsed.query, leading_path_allowed=False) if parsed.query else ""
    clean_fragment = _strip_delimited_params(parsed.fragment, leading_path_allowed=True) if parsed.fragment else ""
    rebuilt = urlunsplit((parsed.scheme, clean_netloc, clean_path, clean_query, clean_fragment))
    if _SENSITIVE_QUERY_PARAM_RE.search(rebuilt):
        return scrub_secrets(rebuilt)
    return rebuilt


def strip_sensitive_query_text(query: str) -> str:
    """Strip sensitive query/fragment/path parameters from URL tokens inside a search query string."""
    if not isinstance(query, str) or "://" not in query:
        return query if isinstance(query, str) else ""
    return re.sub(r"\S+", lambda m: _strip_single_query_url_token(m.group(0)), query)


def _redact_delimited_params(raw_part: str, sentinel: str) -> str:
    if not raw_part:
        return ""
    tokens = _PARAM_DELIM_SPLIT_RE.split(raw_part)
    out: list[str] = []
    for idx, tok in enumerate(tokens):
        if idx % 2 == 1 or not tok:
            out.append(tok)
            continue
        eq_match = _ENCODED_EQ_SPLIT_RE.search(tok)
        if eq_match:
            raw_key = tok[: eq_match.start()]
            sep = eq_match.group(0)
            if is_sensitive_key(raw_key):
                out.append(f"{raw_key}{sep}{sentinel}")
                continue
        out.append(tok)
    return "".join(out)


def sanitize_url_query_secrets(url: str) -> str:
    """Replace sensitive query or fragment parameter values with [REDACTED] (idempotent across repeated calls)."""
    if not isinstance(url, str) or not url:
        return ""
    sentinel = f"__FSF_U_{os.urandom(8).hex()}__"
    while sentinel in url:
        sentinel = f"__FSF_U_{os.urandom(8).hex()}__"

    seeded = _EXISTING_REDACTED_RE.sub(sentinel, url)
    try:
        parsed = urlsplit(seeded)
    except ValueError:
        scrubbed = _SENSITIVE_QUERY_PARAM_RE.sub(lambda m: m.group(1) + sentinel, seeded)
        return scrubbed.replace(sentinel, "[REDACTED]")

    clean_query = _redact_delimited_params(parsed.query, sentinel) if parsed.query else parsed.query
    clean_fragment = _redact_delimited_params(parsed.fragment, sentinel) if parsed.fragment else parsed.fragment
    rebuilt = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, clean_query, clean_fragment))
    scrubbed = _SENSITIVE_QUERY_PARAM_RE.sub(lambda m: m.group(1) + sentinel, rebuilt)
    return scrubbed.replace(sentinel, "[REDACTED]")


def safe_exc_text(exc: BaseException) -> str:
    """Extract exception text without raising TypeError on tuple-arg URLError or custom exceptions."""
    if not isinstance(exc, BaseException):
        return str(exc)
    try:
        rendered = str(exc)
        if isinstance(rendered, str) and rendered:
            return rendered
    except Exception:
        pass
    pieces: list[str] = []
    reason = getattr(exc, "reason", None)
    if reason is not None:
        pieces.append(reason if isinstance(reason, str) else repr(reason))
    for arg in getattr(exc, "args", ()):
        pieces.append(arg if isinstance(arg, str) else repr(arg))
    joined = " ".join(piece for piece in pieces if piece)
    return joined or type(exc).__name__


def _hex_ci(hex_str: str) -> str:
    return "".join(f"[{c.lower()}{c.upper()}]" if c.isalpha() else c for c in hex_str)


def _char_escape_atom(ch: str) -> str:
    if ch.isascii() and ch.isalnum():
        return re.escape(ch)

    alts: list[str] = [re.escape(ch)]
    if ch == "\n":
        alts.extend([r"\r\n", r"\\r\\n", r"\\n"])
    elif ch == "\r":
        alts.append(r"\\r")
    elif ch == "\t":
        alts.append(r"\\t")
    elif ch == " ":
        alts.extend([r"\+", r"%(?:25)*2[bB]"])

    if ch in "\"\\/'":
        alts.append(r"\\" + re.escape(ch))
    if ch in _HTML_ENTITY_ALT:
        alts.extend(re.escape(ent) for ent in _HTML_ENTITY_ALT[ch])
    else:
        esc_html = html.escape(ch, quote=True)
        if esc_html != ch:
            alts.append(re.escape(esc_html))

    utf8_pct = "".join(f"%(?:25)*{_hex_ci(f'{b:02x}')}" for b in ch.encode("utf-8"))
    alts.append(utf8_pct)

    code = ord(ch)
    if code <= 0xFFFF:
        alts.append(r"\\[uU]" + _hex_ci(f"{code:04x}"))
        if code <= 0xFF:
            alts.append(r"\\x" + _hex_ci(f"{code:02x}"))
    else:
        alts.append(r"\\U" + _hex_ci(f"{code:08x}"))

    deduped = list(dict.fromkeys(alts))
    return "(?:" + "|".join(deduped) + ")"


def _compile_base64_pattern(b64_text: str) -> re.Pattern[str]:
    wrap_sep = r"(?:\r?\n|\\r\\n|\\n)?"
    atoms: list[str] = []
    for idx, ch in enumerate(b64_text):
        if ch.isalnum() or ch in {"-", "_"}:
            atom = re.escape(ch)
        else:
            atom = _char_escape_atom(ch)
        atoms.append(atom)
        if idx + 1 < len(b64_text):
            atoms.append(wrap_sep)
    return re.compile("".join(atoms))


def _compile_secret_patterns(secret: str) -> list[tuple[int, re.Pattern[str]]]:
    norm_forms = list(
        dict.fromkeys(
            form
            for form in (
                secret,
                unicodedata.normalize("NFC", secret),
                unicodedata.normalize("NFD", secret),
                unicodedata.normalize("NFKC", secret),
                unquote(secret),
                unquote_plus(secret),
            )
            if form and (len(form) >= 3 or form == secret)
        )
    )

    compiled: list[tuple[int, re.Pattern[str]]] = []
    seen_b64: set[str] = set()
    for base in norm_forms:
        char_pat = re.compile("".join(_char_escape_atom(ch) for ch in base))
        compiled.append((len(base) * 4, char_pat))

        raw_bytes = base.encode("utf-8")
        for b64_cand in (
            base64.b64encode(raw_bytes).decode("ascii"),
            base64.urlsafe_b64encode(raw_bytes).decode("ascii"),
        ):
            for variant in (b64_cand, b64_cand.rstrip("=")):
                if len(variant) >= 4 and variant not in seen_b64:
                    seen_b64.add(variant)
                    compiled.append((len(variant) * 3, _compile_base64_pattern(variant)))
    return compiled


def scrub_secrets(text: str, secrets: Iterable[str | None] = ()) -> str:
    """Scrub encoded/escaped secret variants, Authorization/API-key headers, and URL query/fragment secrets."""
    if not isinstance(text, str) or not text:
        return ""

    sentinel = f"__FSF_S_{os.urandom(8).hex()}__"
    while sentinel in text:
        sentinel = f"__FSF_S_{os.urandom(8).hex()}__"

    scrubbed = _EXISTING_REDACTED_RE.sub(sentinel, text)

    patterns: list[tuple[int, re.Pattern[str]] | tuple[int, str]] = []
    seen_secrets: set[str] = set()
    for secret in secrets or ():
        if isinstance(secret, str) and secret and secret not in seen_secrets:
            seen_secrets.add(secret)
            patterns.extend(_compile_secret_patterns(secret))

    for _, pattern in sorted(patterns, key=lambda item: item[0], reverse=True):
        scrubbed = pattern.sub(lambda _: sentinel, scrubbed)  # type: ignore[union-attr]

    scrubbed = _EXISTING_REDACTED_RE.sub(sentinel, scrubbed)
    scrubbed = _AUTH_HEADER_SECRET_RE.sub(lambda m: m.group(1) + sentinel, scrubbed)
    scrubbed = _X_API_KEY_HEADER_RE.sub(lambda m: m.group(1) + sentinel, scrubbed)
    scrubbed = _SENSITIVE_QUERY_PARAM_RE.sub(lambda m: m.group(1) + sentinel, scrubbed)
    return scrubbed.replace(sentinel, "[REDACTED]")
