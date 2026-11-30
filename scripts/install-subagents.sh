#!/usr/bin/env bash
# Installs the standing subagents from templates/agents/ into ~/agent/.claude/agents/:
#   reviewer          – reviews a diff before the agent commits non-trivial changes (read only)
#   untrusted-reader  – reads emails, web pages and other people's text with no write/run tools,
#                       so prompt injection in that text can't make the agent do anything
# Never overwrites a subagent that already exists (you or your agent may have tailored it).
# Run by install-services.sh, so both new setups and updates get them. Never fails the caller.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# Names are free text (may contain & | \), so fill the templates in Python like init-agent.sh does,
# writing to a temp file first so a failure never leaves an empty subagent behind.
python3 -I - "$REPO" <<'PY' || echo "Subagents not installed (see above); everything else is unaffected."
import os, re, sys, tempfile
repo = sys.argv[1]
conf = {}
for line in open(os.path.join(repo, "agent.conf")):
    m = re.match(r'^([A-Z_]+)="?(.*?)"?\s*$', line)
    if m:
        conf[m.group(1)] = m.group(2)
src_dir, dst_dir = os.path.join(repo, "templates", "agents"), os.path.join(repo, ".claude", "agents")
if not os.path.isdir(src_dir):
    sys.exit(0)
os.makedirs(dst_dir, exist_ok=True)
for name in sorted(n for n in os.listdir(src_dir) if n.endswith(".md")):
    dest = os.path.join(dst_dir, name)
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        print(f"Subagent {name[:-3]} already there, left as is.")
        continue
    text = open(os.path.join(src_dir, name)).read()
    text = text.replace("{AgentName}", conf.get("AGENT_NAME", "your agent")).replace("{UserName}", conf.get("USER_NAME", "your user"))
    fd, tmp = tempfile.mkstemp(dir=dst_dir, suffix=".tmp")
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.replace(tmp, dest)
    print(f"Installed subagent {name[:-3]}.")
PY
exit 0
