"""Can this address receive mail? Checked before a public form emails a
stranger-typed address (sign-up verification, resend, password reset).

Three checks, standard library only (a new pip package needs the server
Terminal, which isn't available):

1. Syntax: upload.EMAIL_RE plus a few length/shape rules.
2. Not a known disposable-mailbox domain (a short built-in list).
3. The domain has a mail server: an MX record, or an A/AAAA record when
   there's no MX (RFC 5321 §5.1). A "null MX" (RFC 7505) means the domain
   takes no mail. Any DNS error or timeout counts as "can't receive mail",
   so a form sends nothing rather than guessing.

Answers are cached in-process for an hour per domain, so a burst of
submissions doesn't become a burst of DNS lookups."""

import logging
import random
import socket
import struct
import threading
import time

from app.collections import upload

logger = logging.getLogger(__name__)

DNS_TIMEOUT_SECONDS = 3.0
CACHE_SECONDS = 3600
_CACHE_MAX = 5000

# Throwaway-inbox services seen in sign-up abuse. Not exhaustive by design:
# the per-address and site-wide send limits are what actually stop a flood.
DISPOSABLE_DOMAINS = frozenset({
    "10minutemail.com", "10minutemail.net", "20minutemail.com", "33mail.com", "anonaddy.me", "burnermail.io",
    "dispostable.com", "dropmail.me", "emailondeck.com", "fakeinbox.com", "fakemail.net", "getairmail.com",
    "getnada.com", "guerrillamail.biz", "guerrillamail.com", "guerrillamail.de", "guerrillamail.info",
    "guerrillamail.net", "guerrillamail.org", "guerrillamailblock.com", "harakirimail.com", "inboxbear.com",
    "jetable.org", "mail.tm", "mailcatch.com", "maildrop.cc", "mailinator.com", "mailinator.net",
    "mailinator2.com", "mailnesia.com", "mailpoof.com", "mailsac.com", "mintemail.com", "moakt.com",
    "mohmal.com", "mytemp.email", "nada.email", "sharklasers.com", "spam4.me", "spamgourmet.com",
    "temp-mail.io", "temp-mail.org", "tempail.com", "tempmail.dev", "tempmail.net", "tempmailo.com",
    "tempr.email", "throwawaymail.com", "tmail.ws", "tmpmail.net", "tmpmail.org", "trashmail.com",
    "trashmail.de", "trashmail.net", "yopmail.com", "yopmail.fr", "yopmail.net", "emailfake.com",
    "grr.la", "pokemail.net", "spambox.us", "mailnull.com", "luxusmail.org", "minutemail.com",
})

_cache: dict[str, tuple[float, bool]] = {}
_lock = threading.Lock()


def syntax_ok(email: str) -> bool:
    if not email or len(email) > 254 or not upload.EMAIL_RE.match(email):
        return False
    local, _, domain = email.rpartition("@")
    if not local or len(local) > 64 or ".." in email or local.startswith(".") or local.endswith("."):
        return False
    labels = domain.split(".")
    return len(labels) >= 2 and all(0 < len(lb) <= 63 and not lb.startswith("-") and not lb.endswith("-")
                                    for lb in labels)


def is_disposable(domain: str) -> bool:
    domain = domain.lower().rstrip(".")
    parts = domain.split(".")
    # also catch subdomains, e.g. abc.mailinator.com
    return any(".".join(parts[i:]) in DISPOSABLE_DOMAINS for i in range(len(parts) - 1))


def problem(email: str) -> str | None:
    """None when the address may be emailed; otherwise a short reason code
    ("syntax", "disposable", "no_mail_server") for logs and tests. Never
    shown to the visitor on resend / reset (those answers stay neutral)."""
    email = (email or "").strip().lower()
    if not syntax_ok(email):
        return "syntax"
    domain = email.rpartition("@")[2]
    if is_disposable(domain):
        return "disposable"
    if not has_mail_server(domain):
        return "no_mail_server"
    return None


def has_mail_server(domain: str) -> bool:
    domain = domain.lower().rstrip(".")
    now = time.monotonic()
    with _lock:
        hit = _cache.get(domain)
        if hit and hit[0] > now:
            return hit[1]
    try:
        ok = _lookup(domain)
    except Exception as exc:  # DNS error or timeout: don't send
        logger.info("email check: DNS lookup failed (%s)", type(exc).__name__)
        ok = False
    with _lock:
        if len(_cache) >= _CACHE_MAX:
            _cache.clear()
        _cache[domain] = (now + CACHE_SECONDS, ok)
    return ok


def clear_cache() -> None:
    with _lock:
        _cache.clear()


# ---------------------------------------------------------------- a minimal DNS MX query (stdlib only)

class DnsError(Exception):
    pass


NXDOMAIN = 3
TYPE_MX = 15


def _lookup(domain: str) -> bool:
    rcode, mx_hosts = query_mx(domain)
    if rcode == NXDOMAIN:
        return False
    if rcode != 0:
        raise DnsError(f"rcode {rcode}")
    if mx_hosts:
        return any(h not in ("", ".") for h in mx_hosts)  # only a null MX ("0 .") → takes no mail
    # No MX: fall back to an A/AAAA record (implicit MX).
    socket.setdefaulttimeout(DNS_TIMEOUT_SECONDS)
    try:
        return bool(socket.getaddrinfo(domain, 25, proto=socket.IPPROTO_TCP))
    except socket.gaierror:
        return False


def _nameservers() -> list[str]:
    servers = []
    try:
        with open("/etc/resolv.conf") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "nameserver":
                    servers.append(parts[1])
    except OSError:
        pass
    return servers or ["127.0.0.1"]


def _encode_name(name: str) -> bytes:
    out = b""
    for label in name.split("."):
        raw = label.encode("idna")
        if not 0 < len(raw) <= 63:
            raise DnsError("bad label")
        out += bytes([len(raw)]) + raw
    return out + b"\x00"


def _read_name(msg: bytes, pos: int) -> tuple[str, int]:
    labels, jumped, end, hops = [], False, pos, 0
    while True:
        if pos >= len(msg) or hops > 64:
            raise DnsError("bad name")
        length = msg[pos]
        if length & 0xC0 == 0xC0:  # compression pointer
            if not jumped:
                end = pos + 2
            pos = ((length & 0x3F) << 8) | msg[pos + 1]
            jumped, hops = True, hops + 1
            continue
        pos += 1
        if length == 0:
            break
        labels.append(msg[pos:pos + length].decode("ascii", "replace"))
        pos += length
    return ".".join(labels), (end if jumped else pos)


def query_mx(domain: str) -> tuple[int, list[str]]:
    """(rcode, MX host names) from the system resolver, over UDP (TCP when truncated)."""
    qid = random.randint(0, 0xFFFF)
    packet = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + _encode_name(domain) + struct.pack(">HH", TYPE_MX, 1)
    last: Exception | None = None
    for server in _nameservers()[:3]:
        family = socket.AF_INET6 if ":" in server else socket.AF_INET
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as s:
                s.settimeout(DNS_TIMEOUT_SECONDS)
                s.sendto(packet, (server, 53))
                data, _ = s.recvfrom(4096)
            if len(data) >= 4 and data[2] & 0x02:  # truncated: ask again over TCP
                with socket.create_connection((server, 53), timeout=DNS_TIMEOUT_SECONDS) as s:
                    s.sendall(struct.pack(">H", len(packet)) + packet)
                    size = struct.unpack(">H", _recv_exact(s, 2))[0]
                    data = _recv_exact(s, size)
            return _parse(data, qid)
        except (OSError, DnsError, struct.error, IndexError) as exc:
            last = exc
    raise DnsError(str(last) if last else "no nameserver answered")


def _recv_exact(s: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise DnsError("short read")
        buf += chunk
    return buf


def _parse(data: bytes, qid: int) -> tuple[int, list[str]]:
    rid, flags, qd, an, _, _ = struct.unpack(">HHHHHH", data[:12])
    if rid != qid or not flags & 0x8000:
        raise DnsError("mismatched answer")
    rcode = flags & 0x000F
    pos = 12
    for _ in range(qd):
        _, pos = _read_name(data, pos)
        pos += 4
    hosts = []
    for _ in range(an):
        _, pos = _read_name(data, pos)
        rtype, _, _, rdlen = struct.unpack(">HHIH", data[pos:pos + 10])
        pos += 10
        if rtype == TYPE_MX:
            host, _ = _read_name(data, pos + 2)
            hosts.append(host or ".")
        pos += rdlen
    return rcode, hosts
