#!/usr/bin/env python3
"""Durable reminders for your agent (Telegram).

Reminders live in brain/Reminders/reminders.json (backed up to git with the rest
of the brain) and are sent straight through the Telegram Bot API by
agent-remind.timer, once a minute. So they still arrive if the agent is busy,
restarting or crashed, and nothing is written to anyone's calendar.

The agent uses it when you say "remind me ...". Defaults:
  chat: REMIND_CHAT_ID in agent.conf, else the first allowlisted Telegram user
        (~/.claude/channels/telegram/access.json, set when you paired). The agent
        should pass --chat with the chat_id of whoever asked.
  time zone: REMIND_TZ in agent.conf, else the VM's own time zone (often UTC on a
        fresh VM, so the agent should pass --tz).
A reminder Telegram refuses for good (chat not found, bot blocked) is marked failed
instead of being retried every minute; `list --all` shows it.

Usage:
  remind.py add "2026-11-30 09:00" "Message text" [--tz America/Chicago] [--chat CHAT_ID]
  remind.py list [--all]
  remind.py cancel ID
  remind.py send            # run by the timer: deliver everything that's due
"""
import argparse
import fcntl
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parent.parent
STORE = REPO / "brain" / "Reminders" / "reminders.json"
LOCK = STORE.with_suffix(".lock")
# Same place the Telegram plugin keeps its state (it honours TELEGRAM_STATE_DIR too).
STATE_DIR = Path(os.environ.get("TELEGRAM_STATE_DIR") or Path.home() / ".claude" / "channels" / "telegram")
TOKEN_FILE = STATE_DIR / ".env"
ACCESS_FILE = STATE_DIR / "access.json"


def conf(name):
    """A value from agent.conf (KEY="value" lines), or None."""
    try:
        for line in (REPO / "agent.conf").read_text().splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"') or None
    except OSError:
        pass
    return None


def default_chat():
    if conf("REMIND_CHAT_ID"):
        return conf("REMIND_CHAT_ID")
    try:
        allowed = json.loads(ACCESS_FILE.read_text()).get("allowFrom") or []
        if allowed:
            return str(allowed[0])
    except (OSError, ValueError):
        pass
    return None


def default_tz():
    if conf("REMIND_TZ"):
        return conf("REMIND_TZ")
    try:  # /etc/localtime -> /usr/share/zoneinfo/Area/City
        return os.path.realpath("/etc/localtime").split("zoneinfo/", 1)[1]
    except IndexError:
        return "UTC"

LATE_AFTER_MIN = 15  # flag a reminder as late if it's sent this long after it was due


def load():
    if not STORE.exists():
        return []
    return json.loads(STORE.read_text())


def save(items):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2) + "\n")
    tmp.replace(STORE)


def token():
    for line in TOKEN_FILE.read_text().splitlines():
        if line.startswith("TELEGRAM_BOT_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"')
    sys.exit("no TELEGRAM_BOT_TOKEN in " + str(TOKEN_FILE))


class Refused(Exception):
    """Telegram said no for good (4xx other than 429): retrying won't help."""


def telegram(chat_id, text):
    url = f"https://api.telegram.org/bot{token()}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    try:
        with urllib.request.urlopen(url, data=data, timeout=20) as r:
            return json.load(r).get("ok", False)
    except urllib.error.HTTPError as e:  # the message never includes the URL, so the token isn't printed
        if 400 <= e.code < 500 and e.code != 429:
            raise Refused(f"HTTP {e.code}") from None
        raise


def cmd_add(a):
    if not a.chat:
        sys.exit("no chat id: pair on Telegram first, or set REMIND_CHAT_ID in agent.conf")
    tz = ZoneInfo(a.tz)
    due = datetime.strptime(a.when, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    if due < datetime.now(timezone.utc):
        sys.exit(f"{a.when} {a.tz} is in the past (check the date and --tz); not added")
    item = {
        "id": uuid.uuid4().hex[:8],
        "due_utc": due.astimezone(timezone.utc).isoformat(timespec="minutes"),
        "due_local": f"{a.when} {a.tz}",
        "chat_id": a.chat,
        "text": a.text,
        "created": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "sent": None,
    }
    items = load()
    items.append(item)
    save(items)
    print(f"added {item['id']} for {item['due_local']}")


def cmd_list(a):
    for i in sorted(load(), key=lambda x: x["due_utc"]):
        if (i["sent"] or i.get("failed")) and not a.all:
            continue
        status = f"sent {i['sent']}" if i["sent"] else f"FAILED {i['failed']}" if i.get("failed") else "pending"
        print(f"{i['id']}  {i['due_local']}  [{status}]  {i['text']}")


def cmd_cancel(a):
    items = load()
    kept = [i for i in items if i["id"] != a.id]
    if len(kept) == len(items):
        sys.exit(f"no reminder {a.id}")
    save(kept)
    print(f"cancelled {a.id}")


def cmd_send(a):
    now = datetime.now(timezone.utc)
    items = load()
    changed = False
    for i in items:
        if i["sent"] or i.get("failed"):
            continue
        due = datetime.fromisoformat(i["due_utc"])
        if due > now:
            continue
        text = "⏰ " + i["text"]
        if (now - due).total_seconds() > LATE_AFTER_MIN * 60:
            text += f"\n(late: was due {i['due_local']})"
        try:
            if telegram(i["chat_id"], text):
                i["sent"] = now.isoformat(timespec="minutes")
                changed = True
                print(f"sent {i['id']}")
        except Refused as e:  # chat not found, bot blocked...: stop retrying, keep it visible
            i["failed"] = f"{now.isoformat(timespec='minutes')} {e}"
            changed = True
            print(f"refused {i['id']}: {e}", file=sys.stderr)
        except Exception as e:  # network trouble: leave it pending; next run retries (a timeout after
            # Telegram accepted it can mean one duplicate, which is fine for a reminder)
            print(f"failed {i['id']}: {e}", file=sys.stderr)
    if changed:
        save(items)


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add")
    s.add_argument("when", help='"YYYY-MM-DD HH:MM" in --tz')
    s.add_argument("text")
    s.add_argument("--tz", default=None, help="IANA zone, e.g. America/Chicago (default: REMIND_TZ or the VM's)")
    s.add_argument("--chat", default=None, help="Telegram chat id (default: REMIND_CHAT_ID or the paired user)")
    s = sub.add_parser("list")
    s.add_argument("--all", action="store_true")
    s = sub.add_parser("cancel")
    s.add_argument("id")
    sub.add_parser("send")
    a = p.parse_args()
    if a.cmd == "add":
        a.tz = a.tz or default_tz()
        a.chat = a.chat or default_chat()
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        {"add": cmd_add, "list": cmd_list, "cancel": cmd_cancel, "send": cmd_send}[a.cmd](a)


if __name__ == "__main__":
    main()
