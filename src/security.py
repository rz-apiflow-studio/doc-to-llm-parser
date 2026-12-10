"""Security utilities: SSRF protection with validated IP pinning, bounded streaming downloads, and Base64 decoding."""

from __future__ import annotations

import asyncio
import base64
import binascii
import ipaddress
import os
import re
import socket
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

from .models import (
    DEFAULT_TIMEOUT_SECONDS,
    MAX_FILE_SIZE_BYTES,
    MAX_REDIRECTS,
    DownloadError,
    FileTooLargeError,
    InvalidURLError,
    SSRFBlockedError,
)

# CGNAT / Shared Address Space (RFC 6598)
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_CLOUD_METADATA_IPS = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("fd00:ec2::254"),
}
_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
    "instance-data",
}
_DATA_URI_RE = re.compile(
    r"^data:(?P<mime>[^;,]+)?(?:;charset=[^;,]+)?;base64,(?P<data>.+)$",
    re.IGNORECASE | re.DOTALL,
)


@dataclass
class ValidatedTarget:
    """Represents a URL whose DNS resolution has been validated and pinned to a specific public IP."""

    url: str
    scheme: str
    hostname: str
    port: int
    pinned_ip: str
    host_header: str
    pinned_url: str


@dataclass
class FetchedFile:
    """Represents a temporary file on disk ready for parsing."""

    path: Path
    filename: str
    content_type: str | None
    size_bytes: int

    def cleanup(self) -> None:
        """Delete the temporary file safely."""
        try:
            if self.path.exists():
                self.path.unlink()
        except OSError:
            pass


def _is_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if an IP address belongs to a private, loopback, link-local, or reserved range."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        if _is_forbidden_ip(ip.ipv4_mapped):
            return True

    if ip in _CLOUD_METADATA_IPS:
        return True

    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NETWORK:
        return True

    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _build_pinned_url(parsed, pinned_ip: str, port: int, default_port: int) -> str:
    """Rebuild URL pointing directly at the validated IP literal to prevent DNS rebinding TOCTOU."""
    ip_obj = ipaddress.ip_address(pinned_ip)
    ip_host = f"[{pinned_ip}]" if isinstance(ip_obj, ipaddress.IPv6Address) else pinned_ip
    netloc = ip_host if port == default_port else f"{ip_host}:{port}"
    return urlunparse((parsed.scheme.lower(), netloc, parsed.path or "/", parsed.params, parsed.query, ""))


async def resolve_and_validate_url(url: str) -> ValidatedTarget:
    """Validate URL syntax, scheme, and ALL resolved IPs, returning a pinned IP target."""
    if not url or not isinstance(url, str):
        raise InvalidURLError("URL must be a non-empty string.")

    url = url.strip()
    parsed = urlparse(url)

    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise SSRFBlockedError(f"Blocked URL scheme '{scheme or 'empty'}': only http and https are allowed.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise InvalidURLError("URL is missing a valid hostname.")

    if (
        hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
        or hostname.endswith(".localhost")
    ):
        raise SSRFBlockedError(f"Blocked internal/reserved hostname: '{hostname}'.")

    default_port = 443 if scheme == "https" else 80
    try:
        port = parsed.port or default_port
    except ValueError as exc:
        raise InvalidURLError(f"Invalid port in URL: {exc}") from exc

    # Direct IP literal check first
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_forbidden_ip(literal_ip):
            raise SSRFBlockedError(f"Blocked non-public IP address: '{literal_ip}'.")
        pinned_ip = str(literal_ip)
        ip_host = f"[{pinned_ip}]" if isinstance(literal_ip, ipaddress.IPv6Address) else pinned_ip
        host_header = ip_host if port == default_port else f"{ip_host}:{port}"
        return ValidatedTarget(
            url=url,
            scheme=scheme,
            hostname=hostname,
            port=port,
            pinned_ip=pinned_ip,
            host_header=host_header,
            pinned_url=_build_pinned_url(parsed, pinned_ip, port, default_port),
        )

    # Resolve DNS once and validate EVERY returned IP address
    try:
        addr_infos = await asyncio.to_thread(
            socket.getaddrinfo,
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise InvalidURLError(f"Failed to resolve hostname '{hostname}': {exc}") from exc

    if not addr_infos:
        raise InvalidURLError(f"Hostname '{hostname}' did not resolve to any IP address.")

    validated_ips: list[str] = []
    for info in addr_infos:
        sockaddr = info[4]
        ip_str = sockaddr[0]
        try:
            resolved_ip = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise SSRFBlockedError(f"Invalid resolved IP address '{ip_str}'.") from exc

        if _is_forbidden_ip(resolved_ip):
            raise SSRFBlockedError(
                f"Blocked SSRF attempt: hostname '{hostname}' resolved to non-public IP '{resolved_ip}'."
            )
        validated_ips.append(str(resolved_ip))

    pinned_ip = validated_ips[0]
    host_header = hostname if port == default_port else f"{hostname}:{port}"
    return ValidatedTarget(
        url=url,
        scheme=scheme,
        hostname=hostname,
        port=port,
        pinned_ip=pinned_ip,
        host_header=host_header,
        pinned_url=_build_pinned_url(parsed, pinned_ip, port, default_port),
    )


async def validate_url_ssrf(url: str) -> str:
    """Validate URL syntax, scheme, and resolved IP addresses against SSRF attacks."""
    target = await resolve_and_validate_url(url)
    return target.url


def _filename_from_url_and_headers(url: str, content_disposition: str | None) -> str:
    """Derive a clean filename from Content-Disposition or URL path."""
    if content_disposition:
        match = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', content_disposition, re.IGNORECASE)
        if match:
            candidate = os.path.basename(match.group(1).strip())
            if candidate:
                return candidate

    parsed = urlparse(url)
    candidate = os.path.basename(parsed.path.rstrip("/"))
    return candidate or "document"


async def download_url_to_tempfile(
    url: str,
    *,
    max_bytes: int = MAX_FILE_SIZE_BYTES,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    skip_ssrf_check: bool = False,
) -> FetchedFile:
    """Stream-download a URL to a temporary file with IP-pinned SSRF defense and strict size cap."""
    current_url = url.strip()
    timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, float(timeout_seconds)))
    base_headers = {
        "User-Agent": "AutoStudio-DocToLLMParser/1.0 (+https://apify.com)",
        "Accept": "*/*",
    }

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, headers=base_headers) as client:
        redirects = 0
        while True:
            request_url = current_url
            req_headers: dict[str, str] = {}
            req_extensions: dict[str, str] = {}

            if not skip_ssrf_check:
                target = await resolve_and_validate_url(current_url)
                current_url = target.url
                # Connect directly to the validated IP (eliminates DNS rebinding TOCTOU)
                request_url = target.pinned_url
                req_headers["Host"] = target.host_header
                if target.scheme == "https":
                    req_extensions["sni_hostname"] = target.hostname

            try:
                async with client.stream(
                    "GET",
                    request_url,
                    headers=req_headers or None,
                    extensions=req_extensions or None,
                ) as response:
                    # Handle redirects manually with SSRF validation + IP pinning on every hop
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            raise DownloadError(f"Redirect response ({response.status_code}) missing Location header.")
                        redirects += 1
                        if redirects > MAX_REDIRECTS:
                            raise DownloadError(f"Exceeded maximum redirects ({MAX_REDIRECTS}).")
                        current_url = urljoin(current_url, location)
                        continue

                    if response.status_code >= 400:
                        raise DownloadError(f"HTTP {response.status_code} while fetching '{current_url}'.")

                    # Early Content-Length check
                    content_length_hdr = response.headers.get("content-length")
                    if content_length_hdr:
                        try:
                            declared_size = int(content_length_hdr)
                            if declared_size > max_bytes:
                                raise FileTooLargeError(
                                    f"File size ({declared_size} bytes) exceeds maximum allowed limit ({max_bytes} bytes)."
                                )
                        except ValueError:
                            pass

                    content_type = response.headers.get("content-type")
                    filename = _filename_from_url_and_headers(
                        current_url,
                        response.headers.get("content-disposition"),
                    )
                    suffix = Path(filename).suffix[:16]

                    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
                    tmp_path = Path(tmp.name)
                    total_bytes = 0
                    try:
                        with tmp:
                            async for chunk in response.aiter_bytes(chunk_size=65536):
                                if not chunk:
                                    continue
                                total_bytes += len(chunk)
                                if total_bytes > max_bytes:
                                    raise FileTooLargeError(
                                        f"Streamed file exceeded maximum allowed size of {max_bytes} bytes (50 MB)."
                                    )
                                tmp.write(chunk)
                    except Exception:
                        try:
                            tmp_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                        raise

                    return FetchedFile(
                        path=tmp_path,
                        filename=filename,
                        content_type=content_type,
                        size_bytes=total_bytes,
                    )
            except (SSRFBlockedError, InvalidURLError, FileTooLargeError, DownloadError):
                raise
            except httpx.TimeoutException as exc:
                raise DownloadError(f"Request timed out after {timeout_seconds}s: {exc}") from exc
            except httpx.HTTPError as exc:
                raise DownloadError(f"HTTP error while fetching '{current_url}': {exc}") from exc


def decode_base64_to_tempfile(
    b64_data: str,
    *,
    filename: str = "inline_document",
    content_type: str | None = None,
    max_bytes: int = MAX_FILE_SIZE_BYTES,
) -> FetchedFile:
    """Decode raw Base64 or Data URI to a temporary file with strict size cap."""
    if not isinstance(b64_data, str):
        raise DownloadError("Base64 content must be a string.")

    payload = b64_data.strip()
    detected_mime = content_type

    match = _DATA_URI_RE.match(payload)
    if match:
        if not detected_mime and match.group("mime"):
            detected_mime = match.group("mime").strip()
        payload = match.group("data").strip()

    # Fast pre-check before allocating decoded buffer
    compact_len = len(payload) - payload.count("\n") - payload.count("\r") - payload.count(" ")
    estimated_bytes = (compact_len * 3) // 4
    if estimated_bytes > max_bytes + 4:
        raise FileTooLargeError(
            f"Base64 payload (~{estimated_bytes} bytes) exceeds maximum allowed size ({max_bytes} bytes)."
        )

    try:
        decoded = base64.b64decode(payload, validate=False) if payload else b""
    except (binascii.Error, ValueError) as exc:
        raise DownloadError(f"Invalid Base64 content: {exc}") from exc

    if len(decoded) > max_bytes:
        raise FileTooLargeError(
            f"Decoded file size ({len(decoded)} bytes) exceeds maximum allowed size ({max_bytes} bytes)."
        )

    clean_filename = os.path.basename(filename or "inline_document") or "inline_document"
    suffix = Path(clean_filename).suffix[:16]

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    tmp_path = Path(tmp.name)
    try:
        with tmp:
            tmp.write(decoded)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return FetchedFile(
        path=tmp_path,
        filename=clean_filename,
        content_type=detected_mime,
        size_bytes=len(decoded),
    )
