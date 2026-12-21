from __future__ import annotations

import socket
from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.errors import InvalidURLError
from app.core.security import (
    MAX_URL_LENGTH,
    redact_url,
    safe_resolve_child,
    sanitize_filename,
    validate_task_id,
    validate_url,
)


def _fake_addrinfo(ip: str):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    addr = (ip, 80, 0, 0) if ":" in ip else (ip, 80)
    return [(family, socket.SOCK_STREAM, 6, "", addr)]


class TestValidateURL:
    @pytest.mark.parametrize(
        "url",
        [
            "",
            "   ",
            "ftp://example.com/video.mp4",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "data:text/html,<h1>hi</h1>",
            "http://",
            "https:///path",
            "http://localhost",
            "http://localhost:8000/test",
            "http://LOCALHOST/secret",
            "http://sub.localhost/test",
            "http://127.0.0.1",
            "http://127.0.0.2:8080",
            "http://0.0.0.0",
            "http://10.0.0.1",
            "http://172.16.0.1",
            "http://172.31.255.254",
            "http://192.168.1.1",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/",
            "http://[::ffff:127.0.0.1]/",
            "http://[fc00::1]/",
            "http://[fe80::1]/",
            "http://100.64.0.1/",
            "http://2130706433/",
            "http://0x7f000001/",
            "https://example.com/video\r\nInjected: header",
            "https://example.com/" + "a" * MAX_URL_LENGTH,
        ],
    )
    def test_blocks_invalid_and_ssrf_urls(self, url: str) -> None:
        with pytest.raises(InvalidURLError):
            validate_url(url)

    def test_blocks_hostname_resolving_to_private_ip(self) -> None:
        with patch("socket.getaddrinfo", return_value=_fake_addrinfo("192.168.1.50")):
            with pytest.raises(InvalidURLError):
                validate_url("https://evil.example/video")

    def test_blocks_hostname_resolving_to_mixed_public_and_private_ips(self) -> None:
        mixed = _fake_addrinfo("93.184.216.34") + _fake_addrinfo("10.0.0.5")
        with patch("socket.getaddrinfo", return_value=mixed):
            with pytest.raises(InvalidURLError):
                validate_url("https://rebind.example/video")

    def test_allows_public_http_and_https_urls(self) -> None:
        with patch("socket.getaddrinfo", return_value=_fake_addrinfo("93.184.216.34")):
            assert (
                validate_url("  https://www.youtube.com/watch?v=dQw4w9WgXcQ  ")
                == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
            )
            assert (
                validate_url("http://example.com/video.mp4")
                == "http://example.com/video.mp4"
            )

    def test_dns_failure_raises_invalid_url(self) -> None:
        with patch("socket.getaddrinfo", side_effect=socket.gaierror("fail")):
            with pytest.raises(InvalidURLError):
                validate_url("https://nonexistent.invalid/video")


class TestHelpers:
    def test_validate_task_id(self) -> None:
        valid = "123e4567-e89b-12d3-a456-426614174000"
        assert validate_task_id(valid) == valid

        for bad in ["../etc/passwd", "not-a-uuid", "", "1234"]:
            with pytest.raises(InvalidURLError):
                validate_task_id(bad)

    def test_sanitize_filename(self) -> None:
        assert sanitize_filename("../../evil/path:video*.mp4") == "path video .mp4".replace(" .mp4", ".mp4")
        assert sanitize_filename("CON.mp4") == "_CON.mp4"
        assert sanitize_filename("   ...  ") == "video"
        assert sanitize_filename("Tiêu đề tiếng Việt: hay nhất!.mp4") == "Tiêu đề tiếng Việt hay nhất!.mp4"
        long_name = sanitize_filename("a" * 300 + ".mp4", max_length=100)
        assert len(long_name) <= 100
        assert long_name.endswith(".mp4")

    def test_safe_resolve_child_prevents_traversal(self, tmp_path: Path) -> None:
        child = safe_resolve_child(tmp_path, "abc", "video.mp4")
        assert tmp_path.resolve() in child.parents

        with pytest.raises(InvalidURLError):
            safe_resolve_child(tmp_path, "..", "outside.txt")

    def test_redact_url_removes_secrets(self) -> None:
        redacted = redact_url("https://user:secret@example.com/watch?token=abc&sig=123#frag")
        assert "user" not in redacted
        assert "secret" not in redacted
        assert "token" not in redacted
        assert "abc" not in redacted
        assert redacted == "https://example.com/watch"
