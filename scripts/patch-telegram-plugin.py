#!/usr/bin/env python3
"""Local patch for the official Telegram channel plugin (v0.0.7): pass the quoted
message (reply_to_message) through to Claude as reply_to_* meta, so when you reply
to one of the agent's earlier messages it knows which one you mean.

Idempotent and safe: agent.service runs it before every start (ExecStartPre, a failure
never blocks startup), so it re-applies after plugin updates. If the plugin's code
changed and the anchors aren't found, it changes nothing and exits with a message.
Retire it once the official plugin passes quoted replies itself (upstream PR #7048)."""
import glob, os, sys

MARK = "reply_to_message_id"
ANCHOR = "        ...(imagePath ? { image_path: imagePath } : {}),\n"
INSERT = ANCHOR + """        // The message this one replies to (quote), so Claude knows what's being answered.
        ...(ctx.message?.reply_to_message ? {
          reply_to_message_id: String(ctx.message.reply_to_message.message_id),
          ...(ctx.message.reply_to_message.from ? { reply_to_user: safeName(ctx.message.reply_to_message.from.username ?? String(ctx.message.reply_to_message.from.id)) } : {}),
          ...(quotedText(ctx.message.reply_to_message) && quoteTrusted(ctx.message.reply_to_message) ? { reply_to_text: quotedText(ctx.message.reply_to_message) } : {}),
        } : {}),
"""
HELPER_ANCHOR = "async function handleInbound(\n"
HELPER = """// Quoted text: Claude Code escapes meta values itself (escapeXmlAttr), so delimiters are left alone
// (stripping them mangled code, URLs and [1]-style markers). It does not flatten whitespace, and a
// newline would make the <channel> tag span lines, so that part stays. Capped at 1000 with a trailing ….
function quotedText(m: { text?: string; caption?: string }): string | undefined {
  const t = m.text ?? m.caption
  if (!t) return undefined
  const clean = t.replace(/\\s+/g, ' ').trim()
  return clean.length > 1000 ? clean.slice(0, 1000) + '…' : clean
}

// Only pass the quoted TEXT when it was written by this bot or by an allowlisted user: in a group,
// someone not paired could otherwise get text to the agent by having it quoted. (id/user still pass.)
function quoteTrusted(m: { from?: { id?: number; is_bot?: boolean; username?: string } }): boolean {
  if (!m.from) return false
  if (m.from.is_bot && m.from.username === botUsername) return true
  try { return loadAccess().allowFrom.includes(String(m.from.id)) } catch { return false }
}

""" + HELPER_ANCHOR

INSTR_ANCHOR = "omit reply_to for normal responses.'"
INSTR = "omit reply_to for normal responses. If the tag has reply_to_text, that is the message being replied to, flattened to one line; when it ends in …, it was cut at 1000 characters, so ask the user for the rest instead of answering from the fragment.'"

paths = sys.argv[1:] or sorted(glob.glob(os.path.expanduser("~/.claude/plugins/cache/claude-plugins-official/telegram/*/server.ts")))
if not paths:
    print("no Telegram plugin installed: nothing to patch")  # Discord-only installs: not an error
    sys.exit(0)
failed = 0
for path in paths:  # every cached version; one that changed doesn't stop the others
    src = open(path).read()
    if MARK in src:
        print(f"already patched: {path}")
        continue
    missing = [n for n, a in (("anchor", ANCHOR), ("helper", HELPER_ANCHOR), ("loadAccess", "function loadAccess("), ("botUsername", "botUsername")) if a not in src]
    if missing:
        print(f"not patched, plugin code changed ({', '.join(missing)} not found): {path}")
        failed += 1
        continue
    src = src.replace(ANCHOR, INSERT, 1).replace(HELPER_ANCHOR, HELPER, 1).replace(INSTR_ANCHOR, INSTR, 1)
    open(path, "w").write(src)
    print(f"patched: {path}")
sys.exit(1 if failed else 0)
