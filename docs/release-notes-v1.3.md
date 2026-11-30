# ClaudeBox v1.3

Three extras that came out of running an agent day to day.

## What's new
- **Telegram quoted replies.** When you reply to one of the agent's earlier messages, it now sees which one
  (`reply_to_text`, up to 1000 characters). `scripts/patch-telegram-plugin.py` patches the official plugin
  before every start; it changes nothing if the plugin's code has changed, and can be retired once the
  official plugin does this itself. Quoted text is only passed when the bot or a paired user wrote it.
- **Reminders (Telegram).** `scripts/remind.py` plus `agent-remind.timer` (every minute). Reminders are
  stored in the brain and sent by the timer, so they arrive even while the agent is busy or restarting.
- **Two standing subagents.** `reviewer` (reviews code before the agent commits it) and `untrusted-reader`
  (reads emails, web pages and other people's text with no tools that can act, so instructions hidden in
  them can't steer the agent). Installed into `~/agent/.claude/agents/`; existing files are never replaced.

## Updating an existing agent
Follow "Updating to a newer ClaudeBox" in the README (merge `v1.3`, rerun `bootstrap.sh` and
`scripts/install-services.sh`). Then tell your agent:

> Add these two bullets to the Operational Notes in your CLAUDE.md, from ~/agent/templates/CLAUDE.md:
> the "Reminders" one (only if you're on Telegram) and the "Subagents" one.

Optional: put `REMIND_TZ="America/Chicago"` (your zone) in `~/agent/agent.conf` as the fallback time zone.
