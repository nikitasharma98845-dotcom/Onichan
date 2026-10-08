"""Owner-only SSH reachability checks for an uploaded VPS list."""

from __future__ import annotations

import asyncio
import io
import ipaddress
import re
import socket
import time

from telegram.error import TelegramError
from telegram.ext import CommandHandler, MessageHandler, filters

DEFAULT_PORT = 22
MAX_TARGETS = 100
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_CONCURRENCY = 20
MAX_ADDRESSES_PER_HOST = 4
CONNECT_TIMEOUT_SECONDS = 3.0
RETRIES = 1

_URL_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*://|www\.)", re.IGNORECASE)
_DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$",
    re.IGNORECASE,
)
_BRACKETED_IPV6_RE = re.compile(r"^\[([^\]]+)\](?::(\d+))?$")
_CREDENTIAL_ROW_RE = re.compile(
    r"^(?P<host>\[[^\]]+\]|[^\[\]:\s]+):(?P<port>\d+):"
    r"(?P<username>[^:\s]+):(?P<password>.+)$"
)
_active_scans: set[int] = set()


def _address_allowed(value: str, allow_private: bool) -> bool:
    """Allow public addresses by default and private addresses only on request."""
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if address.is_multicast or address.is_reserved or address.is_unspecified:
        return False
    if address.is_global:
        return True
    return bool(
        allow_private
        and (address.is_private or address.is_loopback or address.is_link_local)
    )


def _split_host_port(token: str, default_port: int) -> tuple[str, int]:
    match = _BRACKETED_IPV6_RE.fullmatch(token)
    if match:
        return match.group(1), int(match.group(2)) if match.group(2) else default_port

    try:
        ipaddress.ip_address(token)
        return token, default_port
    except ValueError:
        pass

    # Legacy VPS lists can contain host:port:user:password entries. Only the
    # host and port are used; credentials are neither tested nor returned.
    host, separator, remainder = token.partition(":")
    if separator:
        port_text = remainder.split(":", 1)[0]
        if port_text.isdigit():
            return host, int(port_text)
    return token, default_port


def _validate_host(host: str) -> tuple[str | None, ipaddress.IPv4Address | ipaddress.IPv6Address | None]:
    host = host.strip().strip("[]").rstrip(".")
    try:
        address = ipaddress.ip_address(host)
        return str(address), address
    except ValueError:
        if _DOMAIN_RE.fullmatch(host):
            return host.lower(), None
        return None, None


def _format_endpoint(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def parse_input(
    text: str,
    default_port: int = DEFAULT_PORT,
    allow_private: bool = False,
    max_targets: int = MAX_TARGETS,
) -> tuple[list[tuple[str, int]], dict[str, int | bool]]:
    """Parse host records while discarding credential values after recognizing them."""
    if not 1 <= default_port <= 65535:
        raise ValueError("port must be between 1 and 65535")

    stats: dict[str, int | bool] = {
        "lines": 0,
        "urls_removed": 0,
        "invalid": 0,
        "private": 0,
        "duplicates": 0,
        "credential_rows": 0,
        "limit_exceeded": False,
    }
    seen: set[tuple[str, int]] = set()
    targets: list[tuple[str, int]] = []

    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        line = line.lstrip()
        stats["lines"] += 1

        try:
            ipaddress.ip_address(line)
            is_bare_ip = True
        except ValueError:
            is_bare_ip = False

        credential_row = None if is_bare_ip else _CREDENTIAL_ROW_RE.fullmatch(line)
        if is_bare_ip:
            raw_host, port = _split_host_port(line, default_port)
        elif credential_row:
            if not credential_row.group("username") or not credential_row.group("password"):
                stats["invalid"] += 1
                continue
            raw_host = credential_row.group("host")
            port = int(credential_row.group("port"))
            stats["credential_rows"] += 1
        else:
            token = re.split(r"[\s,;|]+", line, maxsplit=1)[0]
            if _URL_RE.match(token) or any(
                char in token for char in ("/", "@", "?")
            ):
                stats["urls_removed"] += 1
                continue
            raw_host, port = _split_host_port(token, default_port)

        host, address = _validate_host(raw_host)
        if not host or not 1 <= port <= 65535:
            stats["invalid"] += 1
            continue
        if address is not None and not _address_allowed(str(address), allow_private):
            stats["private"] += 1
            continue

        target = (host, port)
        if target in seen:
            stats["duplicates"] += 1
            continue
        seen.add(target)
        targets.append(target)
        if len(targets) > max_targets:
            stats["limit_exceeded"] = True
            break

    return targets, stats


def _parse_options(args: list[str]) -> tuple[int, bool]:
    port = DEFAULT_PORT
    has_port = False
    allow_private = False
    for arg in args:
        value = arg.lower()
        if value in {"private", "local"}:
            allow_private = True
        elif value.isdigit() and not has_port:
            port = int(value)
            if not 1 <= port <= 65535:
                raise ValueError
            has_port = True
        else:
            raise ValueError
    return port, allow_private


async def _check_target(
    host: str, port: int, allow_private: bool
) -> tuple[bool, bool]:
    """Return (SSH_banner_seen, blocked_private_dns_result); never authenticate."""
    loop = asyncio.get_running_loop()
    for _ in range(RETRIES):
        try:
            addresses = await asyncio.wait_for(
                loop.getaddrinfo(host, port, type=socket.SOCK_STREAM),
                timeout=CONNECT_TIMEOUT_SECONDS,
            )
        except Exception:
            continue
        if not addresses:
            return False, False

        # Resolve once and connect to those exact IPs. Do not re-resolve a
        # hostname between filtering it and opening the socket.
        unique: list[tuple[int, str]] = []
        seen: set[tuple[int, str]] = set()
        for family, _socktype, _protocol, _canonname, sockaddr in addresses:
            ip_text = sockaddr[0]
            key = (family, ip_text)
            if key not in seen:
                seen.add(key)
                unique.append(key)

        if any(not _address_allowed(ip_text, allow_private) for _, ip_text in unique):
            return False, True

        for family, ip_text in unique[:MAX_ADDRESSES_PER_HOST]:
            writer = None
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(ip_text, port, family=family),
                    timeout=CONNECT_TIMEOUT_SECONDS,
                )
                deadline = loop.time() + CONNECT_TIMEOUT_SECONDS
                for _ in range(5):
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        break
                    banner = await asyncio.wait_for(
                        reader.readline(), timeout=remaining
                    )
                    if not banner or len(banner) > 255:
                        break
                    if banner.startswith((b"SSH-2.0-", b"SSH-1.99-")):
                        return True, False
                    if banner.startswith(b"SSH-"):
                        break
            except Exception:
                continue
            finally:
                if writer is not None:
                    writer.close()
                    try:
                        await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                    except Exception:
                        pass
        return False, False
    return False, False


async def run_checks(
    targets: list[tuple[str, int]],
    allow_private: bool,
    on_progress,
) -> tuple[list[tuple[str, int]], int]:
    semaphore = asyncio.Semaphore(MAX_CONCURRENCY)
    results: dict[tuple[str, int], bool] = {}
    private_dns_blocked = 0
    completed = 0

    async def worker(target: tuple[str, int]) -> None:
        nonlocal completed, private_dns_blocked
        async with semaphore:
            results[target], blocked = await _check_target(*target, allow_private)
            private_dns_blocked += int(blocked)
        completed += 1
        await on_progress(completed)

    await asyncio.gather(*(worker(target) for target in targets))
    return [target for target in targets if results.get(target)], private_dns_blocked


def _authorized_private(update, owner_id: int) -> bool:
    user, chat = update.effective_user, update.effective_chat
    return bool(
        owner_id > 0
        and user
        and chat
        and user.id == owner_id
        and chat.type == "private"
    )


def _caption_args(message) -> list[str]:
    caption = (getattr(message, "caption", None) or "").strip()
    if not caption:
        return []
    parts = caption.split()
    if parts and parts[0].split("@", 1)[0].lower() == "/vps":
        return parts[1:]
    return []


async def handle_vps(update, context, owner_id: int) -> None:
    if not _authorized_private(update, owner_id):
        return
    message = update.effective_message
    if message is None:
        return

    document = None
    reply = getattr(message, "reply_to_message", None)
    if reply is not None:
        document = getattr(reply, "document", None)
    if document is None:
        document = getattr(message, "document", None)
    if document is None:
        await message.reply_text(
            "Reply to a .txt VPS list with /vps [port] [private], "
            "or attach it with /vps as caption. Credential rows may use "
            "host:port:username:password; login is not tested yet."
        )
        return
    if not (getattr(document, "file_name", "") or "").lower().endswith(".txt"):
        await message.reply_text("Please use a .txt file.")
        return
    declared_size = getattr(document, "file_size", None)
    if declared_size is not None and declared_size > MAX_FILE_BYTES:
        await message.reply_text("File too large (maximum 5 MB).")
        return

    args = list(getattr(context, "args", None) or [])
    if not args:
        args = _caption_args(message)
    try:
        default_port, allow_private = _parse_options(args)
    except ValueError:
        await message.reply_text(
            "Usage: /vps [port] [private]. Port must be 1–65535."
        )
        return

    try:
        telegram_file = await document.get_file()
        content = bytes(await telegram_file.download_as_bytearray())
    except Exception:
        await message.reply_text("Could not download that file. Please try again.")
        return
    if len(content) > MAX_FILE_BYTES:
        await message.reply_text("File too large (maximum 5 MB).")
        return

    targets, stats = parse_input(
        content.decode("utf-8-sig", errors="ignore"),
        default_port,
        allow_private,
    )
    target_count = f">{MAX_TARGETS}" if stats["limit_exceeded"] else str(len(targets))
    report = (
        f"Parsed {stats['lines']} lines\n"
        f"- URLs removed: {stats['urls_removed']}\n"
        f"- Invalid entries removed: {stats['invalid']}\n"
        f"- Private/reserved IPs removed: {stats['private']}\n"
        f"- Duplicates removed: {stats['duplicates']}\n"
        f"- Credential rows parsed (not verified): {stats['credential_rows']}\n"
        f"- Targets to check: {target_count}"
    )
    if stats["limit_exceeded"]:
        await message.reply_text(
            report + f"\n\nLimit is {MAX_TARGETS} targets; nothing was scanned."
        )
        return
    if not targets:
        await message.reply_text(report + "\n\nNothing valid to check.")
        return
    if owner_id in _active_scans:
        await message.reply_text("A VPS check is already running.")
        return

    _active_scans.add(owner_id)
    try:
        status = await message.reply_text(report + "\n\nChecking...")
        last_edit = 0.0

        async def on_progress(done: int) -> None:
            nonlocal last_edit
            now = time.monotonic()
            if now - last_edit < 3 or done >= len(targets):
                return
            last_edit = now
            try:
                await status.edit_text(
                    f"{report}\n\nChecking... {done}/{len(targets)}"
                )
            except TelegramError:
                pass

        active, private_dns_blocked = await run_checks(
            targets, allow_private, on_progress
        )
        final = (
            f"{report}\n\nSSH service responding: {len(active)} / {len(targets)}"
            "\nLogin credentials: not tested (trusted host keys required)"
        )
        if private_dns_blocked:
            final += (
                f"\nSkipped {private_dns_blocked} host(s) resolving to "
                "private/reserved addresses."
            )
        if not active:
            await status.edit_text(final + "\nNo active VPS found.")
            return

        await status.edit_text(final)
        output = io.BytesIO(
            "\n".join(_format_endpoint(host, port) for host, port in active).encode("utf-8")
        )
        output.name = "active_vps.txt"
        await message.reply_document(
            document=output,
            filename=output.name,
            caption=f"{len(active)} SSH services responding; login not verified",
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        try:
            await status.edit_text("The VPS check could not be completed.")
        except Exception:
            pass
    finally:
        _active_scans.discard(owner_id)


def register_vps_handlers(application, owner_id: int) -> None:
    async def callback(update, context):
        await handle_vps(update, context, owner_id)

    # Group 0, registered before the generic document handler, so an uploaded
    # /vps caption is handled before other TXT-file features.
    application.add_handler(CommandHandler("vps", callback), group=0)
    application.add_handler(
        MessageHandler(
            filters.Document.ALL & filters.CaptionRegex(r"^/vps(?:@\w+)?(?:\s|$)"),
            callback,
        ),
        group=0,
    )
