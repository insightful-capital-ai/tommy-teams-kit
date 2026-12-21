"""Which web addresses a chat with other people may open (web_extract, vision on a URL).

Refused: anything that is not plain http(s); this Mac and every private, local or Tailscale
address; single-word hosts (Tailscale's short device names); the dashboard's Tailscale name.
"""

from __future__ import annotations

import ipaddress
import re
import urllib.parse

PRIVATE_SUFFIXES = (".localhost", ".local", ".lan", ".internal", ".home", ".ts.net", ".beta.tailscale.net")
CGNAT = ipaddress.ip_network("100.64.0.0/10")
URL_IN_TEXT = re.compile(r"""(?i)\b(?:https?|file|chrome|devtools|view-source|chrome-extension)://[^\s'"<>)]+""")


def _ip(host: str):
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    if re.fullmatch(r"(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+)){0,3}", host, re.I):
        try:  # 2130706433, 0x7f.1, 127.1: browsers read these as IPv4
            import socket
            return ipaddress.IPv4Address(socket.inet_aton(host))
        except (OSError, ValueError):
            return None
    return None


def refused(url: str) -> str | None:
    """None if a chat with others may open *url*, else a short reason."""
    try:
        u = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return "unreadable address"
    if u.scheme.lower() not in ("http", "https"):
        return f"{u.scheme or 'local'} addresses are off in a shared chat"
    host = (u.hostname or "").lower().rstrip(".")
    if not host:
        return "no host"
    if host == "localhost" or host.endswith(PRIVATE_SUFFIXES):
        return "addresses on this Mac or the private network are off in a shared chat"
    ip = _ip(host)
    if ip is not None:
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified
                or ip.is_multicast or (ip.version == 4 and ip in CGNAT)):
            return "addresses on this Mac or the private network are off in a shared chat"
        return None
    if "." not in host:
        return "single-word hosts (Tailscale device names) are off in a shared chat"
    return None


def refused_in_text(text: str) -> str | None:
    """The first address written in *text* that a shared chat may not open."""
    for m in URL_IN_TEXT.finditer(text or ""):
        if refused(m.group()):
            return m.group()
    return None
