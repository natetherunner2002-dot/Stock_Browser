#!/usr/bin/env bash
# Install Agent Reach (pinned GitHub release, never the PyPI package of the same name) and its X channel
# (OpenCLI + its own headless browser). Skips when there is no X login secret or repo var X_SOURCE=grok.
# Never fails the job: if anything goes wrong, Cameron and Chase just use Grok.
set -u
if [ "${X_SOURCE:-auto}" = "grok" ] || [ -z "${X_AUTH_TOKEN:-}" ] || [ -z "${X_CT0:-}" ]; then
  echo "Agent Reach: skipped (no X_AUTH_TOKEN/X_CT0 secret, or X_SOURCE=grok); Grok will be used."
  exit 0
fi
AR_ZIP="https://github.com/Panniantong/Agent-Reach/releases/download/v1.6.2/agent-reach.zip"
command -v uv >/dev/null || pip install -q uv || { echo "Agent Reach: uv install failed; Grok will be used."; exit 0; }
uv tool install -q "$AR_ZIP" >/dev/null 2>&1 || { echo "Agent Reach: install failed; Grok will be used."; exit 0; }
export PATH="$HOME/.local/bin:$PATH"
[ -n "${GITHUB_PATH:-}" ] && echo "$HOME/.local/bin" >> "$GITHUB_PATH"
if agent-reach add twitter > /tmp/agent-reach-add.json 2>&1 && grep -q '"ok": true' /tmp/agent-reach-add.json; then
  echo "Agent Reach: installed with the X channel."
else
  echo "Agent Reach: adding the X channel failed; Grok will be used."; head -c 600 /tmp/agent-reach-add.json; echo
fi
exit 0
