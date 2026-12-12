"""Shared Host validation for local HTTP services, including ordinary reads."""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlsplit

DEFAULT_HOSTS = {'localhost', 'studio-ui', 'studio-audio', 'game-asset-studio-ui', 'game-asset-studio-audio'}


def _authority_host(authority: str) -> str | None:
    if not authority or any(c.isspace() or ord(c) < 32 for c in authority):
        return None
    if any(c in authority for c in '/\\@,?#') or authority.endswith(':'):
        return None
    try:
        parsed = urlsplit('//' + authority)
        _ = parsed.port  # reject invalid/out-of-range ports
        host = parsed.hostname
        if not host or parsed.path or parsed.query or parsed.fragment:
            return None
        return host.rstrip('.').encode('idna').decode('ascii').lower()
    except (ValueError, UnicodeError):
        return None


def allowed_request_host(authority: str) -> bool:
    host = _authority_host(authority)
    if not host:
        return False
    # Literal addresses preserve direct LAN/remote clients and cannot DNS-rebind.
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    allowed = set(DEFAULT_HOSTS)
    local_name = socket.gethostname().rstrip('.').lower()
    if local_name:
        allowed.add(local_name)
    for raw in os.environ.get('STUDIO_ALLOWED_HOSTS', '').split(','):
        name = _authority_host(raw.strip())
        if name:
            allowed.add(name)
    # Existing explicit trusted-origin configuration also admits its exact host.
    for raw in os.environ.get('STUDIO_ALLOWED_ORIGINS', '').split(','):
        try:
            parsed = urlsplit(raw.strip())
            if parsed.scheme in {'http', 'https'}:
                name = _authority_host(parsed.netloc)
                if name:
                    allowed.add(name)
        except ValueError:
            continue
    return host in allowed


def request_host_is_allowed(headers) -> bool:
    values = headers.getall('Host', [])
    # Forwarded headers are deliberately not trusted as authority.
    return len(values) == 1 and allowed_request_host(values[0])
