#!/usr/bin/env python3
"""
Telegram VPS Checker Bot - FINAL

In Telegram: send a .txt file, then reply to it with  /vps

Options:
  /vps            -> default port 22
  /vps 2222       -> default port 2222
  /vps private    -> also check private/local IPs (skipped by default)

Filtering (always on):
  - ALL URLs are removed (http://..., https://..., www..., anything with / or @)
  - Invalid entries, duplicates, private/reserved IPs, and # comments are removed
  - Accepted lines: ip, ip:port, domain, domain:port, [ipv6]:port, ip:port:user:pass
  - Bot replies with ONLY the active VPS (active_vps.txt)

Setup:
  pip install "python-telegram-bot>=20"
  export BOT_TOKEN="123456:ABC..."        # from @BotFather
  export ALLOWED_USERS="12345678"         # optional: comma-separated Telegram user IDs
  python telegram_vps_bot_final.py
"""

import asyncio
import io
import ipaddress
import os
import re
import time

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ALLOWED = {int(x) for x in os.environ.get("ALLOWED_USERS", "").split(",") if x.strip()}

DEFAULT_PORT = 22
TIMEOUT = 5.0
RETRIES = 2
CONCURRENCY = 200
MAX_HOSTS = 20000
MAX_FILE_BYTES = 5 * 1024 * 1024

URL_RE = re.compile(r"^(?:[a-z][a-z0-9+.\-]*://|www\.)", re.I)
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$", re.I)


# ----------------------------- parsing / filtering -----------------------------

def validate_host(host):
    host = host.strip().strip("[]").rstrip(".")
    try:
        ip = ipaddress.ip_address(host)
        return str(ip), ip
    except ValueError:
        pass
    if DOMAIN_RE.match(host):
        return host.lower(), None
    return None, None


def is_private(ip):
    return ip is not None and (
        ip.is_private or ip.is_loopback or ip.is_link_local or
        ip.is_multicast or ip.is_reserved or ip.is_unspecified
    )


def split_hostport(tok, default_port):
    m = re.match(r"^\[([^\]]+)\](?::(\d+))?$", tok)
    if m:
        return m.group(1), int(m.group(2)) if m.group(2) else default_port
    try:
        ipaddress.ip_address(tok)
        return tok, default_port
    except ValueError:
        pass
    parts = tok.split(":")
    port = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else default_port
    return parts[0], port


def parse_input(text, default_port, allow_private=False):
    stats = dict(lines=0, urls_removed=0, invalid=0, private=0, duplicates=0)
    seen, targets = set(), []

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        stats["lines"] += 1
        tok = re.split(r"[\s,;|]+", line)[0]

        # drop ALL urls
        if URL_RE.match(tok) or "/" in tok or "@" in tok or "?" in tok:
            stats["urls_removed"] += 1
            continue

        host, port = split_hostport(tok, default_port)
        host, ip = validate_host(host)
        if not host or not (1 <= port <= 65535):
            stats["invalid"] += 1
            continue
        if is_private(ip) and not allow_private:
            stats["private"] += 1
            continue
        if (host, port) in seen:
            stats["duplicates"] += 1
            continue
        seen.add((host, port))
        targets.append((host, port))

    return targets, stats


def fmt(host, port):
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


# ----------------------------- checking -----------------------------

async def is_active(host, port):
    for _ in range(RETRIES):
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(host, port), TIMEOUT)
            w.close()
            try:
                await w.wait_closed()
            except Exception:
                pass
            return True
        except Exception:
            continue
    return False


async def run_checks(targets, on_progress):
    sem = asyncio.Semaphore(CONCURRENCY)
    results, done = {}, 0

    async def worker(t):
        nonlocal done
        async with sem:
            results[t] = await is_active(*t)
        done += 1
        await on_progress(done)

    await asyncio.gather(*(worker(t) for t in targets))
    return [t for t in targets if results.get(t)]


# ----------------------------- telegram -----------------------------

def authorized(update: Update):
    return not ALLOWED or (update.effective_user and update.effective_user.id in ALLOWED)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return
    await update.message.reply_text(
        "VPS Checker\n\n"
        "1. Send a .txt file\n"
        "2. Reply to it with /vps\n\n"
        "Options:\n"
        "/vps 2222 - default port\n"
        "/vps private - include private IPs\n\n"
        "All URLs are removed automatically."
    )


async def vps(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not authorized(update):
        return

    doc = None
    if msg.reply_to_message and msg.reply_to_message.document:
        doc = msg.reply_to_message.document
    elif msg.document:
        doc = msg.document
    if not doc:
        await msg.reply_text("Reply to a .txt file with /vps (or send the file with /vps as caption).")
        return
    if not (doc.file_name or "").lower().endswith(".txt"):
        await msg.reply_text("Please use a .txt file.")
        return
    if doc.file_size and doc.file_size > MAX_FILE_BYTES:
        await msg.reply_text("File too large (max 5 MB).")
        return

    port, allow_private = DEFAULT_PORT, False
    args = context.args or []
    if not args and msg.caption:
        args = msg.caption.split()[1:]
    for a in args:
        a = a.lower()
        if a.isdigit():
            port = int(a)
        elif a in ("private", "local"):
            allow_private = True

    tg_file = await doc.get_file()
    raw = await tg_file.download_as_bytearray()
    targets, st = parse_input(raw.decode("utf-8", errors="ignore"), port, allow_private)

    report = (
        f"Parsed {st['lines']} lines\n"
        f"- URLs removed: {st['urls_removed']}\n"
        f"- Invalid removed: {st['invalid']}\n"
        f"- Private IPs removed: {st['private']}\n"
        f"- Duplicates removed: {st['duplicates']}\n"
        f"- To check: {len(targets)}"
    )

    if not targets:
        await msg.reply_text(report + "\n\nNothing valid to check.")
        return
    if len(targets) > MAX_HOSTS:
        await msg.reply_text(report + f"\n\nToo many hosts. Max is {MAX_HOSTS}.")
        return

    status = await msg.reply_text(report + "\n\nChecking...")
    last_edit = 0.0

    async def on_progress(done):
        nonlocal last_edit
        now = time.time()
        if now - last_edit >= 3 and done < len(targets):
            last_edit = now
            try:
                await status.edit_text(f"{report}\n\nChecking... {done}/{len(targets)}")
            except Exception:
                pass

    active = await run_checks(targets, on_progress)
    final = f"{report}\n\nActive: {len(active)} / {len(targets)}"

    if not active:
        await status.edit_text(final + "\nNo active VPS found.")
        return

    await status.edit_text(final)
    out = io.BytesIO("\n".join(fmt(h, p) for h, p in active).encode())
    out.name = "active_vps.txt"
    await msg.reply_document(out, caption=f"{len(active)} active VPS")


def main():
    if not BOT_TOKEN:
        raise SystemExit("Set BOT_TOKEN environment variable first (get it from @BotFather).")
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("vps", vps))
    app.add_handler(MessageHandler(filters.Document.ALL & filters.CaptionRegex(r"^/vps"), vps))
    print("Bot running...")
    app.run_polling()


if __name__ == "__main__":
    main()
