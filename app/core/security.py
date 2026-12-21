from __future__ import annotations

import ipaddress
import re
import socket
import unicodedata
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from app.core.errors import InvalidURLError

MAX_URL_LENGTH = 2048
ALLOWED_SCHEMES = frozenset({"http", "https"})

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
    }
)

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]+')
_WHITESPACE_COLLAPSE = re.compile(r"\s+")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def redact_url(url: str) -> str:
    """Return a safe URL representation without credentials, query string, or fragment."""
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname or ""
        if parts.port:
            host = f"{host}:{parts.port}"
        return urlunsplit((parts.scheme, host, parts.path, "", ""))
    except Exception:
        return "<invalid-url>"


def is_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if the IP address is non-public/internal and must be blocked (SSRF)."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    if (
        ip_obj.is_loopback
        or ip_obj.is_private
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return True

    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK:
        return True

    return not ip_obj.is_global


def _parse_ip_literal(hostname: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(hostname)
    except ValueError:
        return None


def _is_blocked_hostname(hostname: str) -> bool:
    lowered = hostname.rstrip(".").lower()
    if not lowered:
        return True
    if lowered in _BLOCKED_HOSTNAMES:
        return True
    if lowered.endswith(".localhost") or lowered.endswith(".local"):
        return True
    return False


def validate_url(raw_url: str, *, resolve_dns: bool = True) -> str:
    """Validate URL format, scheme, length, and protect against SSRF.

    Returns the stripped URL if valid, or raises InvalidURLError (HTTP 400).
    """
    if not isinstance(raw_url, str):
        raise InvalidURLError("URL phải là chuỗi ký tự.")

    url = raw_url.strip()
    if not url:
        raise InvalidURLError("Vui lòng nhập URL video.")

    if len(url) > MAX_URL_LENGTH:
        raise InvalidURLError(f"URL quá dài (tối đa {MAX_URL_LENGTH} ký tự).")

    if _CONTROL_CHARS.search(url):
        raise InvalidURLError("URL chứa ký tự không hợp lệ.")

    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise InvalidURLError("URL không đúng định dạng.") from exc

    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise InvalidURLError("Chỉ hỗ trợ URL bắt đầu bằng http:// hoặc https://.")

    hostname = parsed.hostname
    if not hostname:
        raise InvalidURLError("URL thiếu tên miền hợp lệ.")

    if _is_blocked_hostname(hostname):
        raise InvalidURLError("URL trỏ tới địa chỉ nội bộ hoặc localhost bị chặn vì lý do bảo mật.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise InvalidURLError("Cổng (port) trong URL không hợp lệ.") from exc

    # Direct IP literal check (also catches alternate notations after checking integer/hex IPs)
    ip_literal = _parse_ip_literal(hostname)
    if ip_literal is not None:
        if is_blocked_ip(ip_literal):
            raise InvalidURLError("URL trỏ tới địa chỉ IP nội bộ bị chặn vì lý do bảo mật.")
        return url

    # Reject single-integer/hex/octal IPv4 obfuscation like http://2130706433 or http://0x7f000001
    if re.fullmatch(r"0x[0-9a-fA-F]+|\d+", hostname):
        raise InvalidURLError("URL sử dụng định dạng địa chỉ IP không được phép.")

    if resolve_dns:
        target_port = port or (443 if scheme == "https" else 80)
        try:
            addr_infos = socket.getaddrinfo(
                hostname,
                target_port,
                type=socket.SOCK_STREAM,
            )
        except socket.gaierror as exc:
            raise InvalidURLError("Không thể phân giải tên miền của URL.") from exc

        if not addr_infos:
            raise InvalidURLError("Không thể phân giải tên miền của URL.")

        for info in addr_infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            resolved_ip_str = sockaddr[0]
            ip_obj = _parse_ip_literal(resolved_ip_str)
            if ip_obj is None or is_blocked_ip(ip_obj):
                raise InvalidURLError(
                    "URL phân giải tới địa chỉ IP nội bộ bị chặn vì lý do bảo mật."
                )

    return url


def validate_task_id(task_id: str) -> str:
    """Validate that task_id is a strict canonical UUIDv4/UUID string."""
    if not isinstance(task_id, str):
        raise InvalidURLError("Mã tác vụ không hợp lệ.")
    try:
        parsed = uuid.UUID(task_id)
    except (ValueError, AttributeError) as exc:
        raise InvalidURLError("Mã tác vụ không hợp lệ.") from exc
    return str(parsed)


def sanitize_filename(filename: str, max_length: int = 120) -> str:
    """Sanitize a filename so it is safe on Windows, macOS, and Linux."""
    if not filename:
        return "video"

    # Strip any path components first
    name = Path(filename.replace("\\", "/")).name
    # Normalize Unicode to NFC so Vietnamese accents stay clean
    name = unicodedata.normalize("NFC", name)

    # Preserve extension if present and valid (e.g. .mp4, .mp3)
    dot_idx = name.rfind(".")
    if 0 < dot_idx < len(name) - 1:
        candidate_ext = name[dot_idx:].strip()
        if re.fullmatch(r"\.[a-zA-Z0-9]{1,9}", candidate_ext):
            stem = name[:dot_idx]
            ext = candidate_ext
        else:
            stem = name
            ext = ""
    else:
        stem = name
        ext = ""

    stem = _INVALID_FILENAME_CHARS.sub(" ", stem)
    stem = _WHITESPACE_COLLAPSE.sub(" ", stem).strip(" .")

    if not stem:
        stem = "video"

    if stem.upper() in _WINDOWS_RESERVED_NAMES:
        stem = f"_{stem}"

    allowed_stem_len = max(1, max_length - len(ext))
    stem = stem[:allowed_stem_len].rstrip(" .")
    if not stem:
        stem = "video"

    return f"{stem}{ext}"


def safe_resolve_child(base_dir: Path, *parts: str) -> Path:
    """Resolve child path under base_dir and prevent path traversal."""
    resolved_base = base_dir.resolve()
    candidate = resolved_base.joinpath(*parts).resolve()
    if resolved_base != candidate and resolved_base not in candidate.parents:
        raise InvalidURLError("Đường dẫn tệp không hợp lệ.")
    return candidate
