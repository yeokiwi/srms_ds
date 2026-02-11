import ipaddress
import re
import socket
from urllib.parse import urlparse


def normalize_url(url: str) -> str:
    """Add https:// if no protocol is specified."""
    url = url.strip()
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    return url


def validate_url(url: str) -> tuple[bool, str]:
    """Validate URL format and check for SSRF risks. Returns (is_valid, error_message)."""
    try:
        parsed = urlparse(url)
    except Exception:
        return False, "Invalid URL format."

    if parsed.scheme not in ("http", "https"):
        return False, "Only HTTP and HTTPS URLs are supported."

    if not parsed.hostname:
        return False, "URL must include a hostname."

    hostname = parsed.hostname

    # Block obviously internal hostnames
    blocked_hosts = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]"}
    if hostname.lower() in blocked_hosts:
        return False, "Scanning internal/localhost addresses is not allowed."

    # Block private/reserved IP ranges
    try:
        ip = ipaddress.ip_address(hostname)
        if ip.is_private or ip.is_reserved or ip.is_loopback or ip.is_link_local:
            return False, "Scanning private or reserved IP addresses is not allowed."
    except ValueError:
        # hostname is not an IP literal — resolve it
        pass

    # DNS resolution check for SSRF
    try:
        resolved = socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
        for family, _type, _proto, _canonname, sockaddr in resolved:
            ip_str = sockaddr[0]
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_reserved or ip.is_loopback or ip.is_link_local:
                return False, "The URL resolves to a private/internal IP address."
    except socket.gaierror:
        return False, f"Could not resolve hostname: {hostname}"

    return True, ""
