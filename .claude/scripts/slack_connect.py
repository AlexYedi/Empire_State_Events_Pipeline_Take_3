#!/usr/bin/env python3
"""slack_connect — one-time check of the ESEP Slack bot on the mini (YED-584, decision YED-583).

Reads the bot token from ~/Developer/esep-private/slack-bot-token (mode 600, outside git), confirms it works,
finds Alex as the workspace's primary owner (no email lookup), opens the bot's DM with him, sends one test
message, and writes ~/Developer/esep-private/slack.json {team, bot_user, alex_user, dm_channel}. Prints no token.

  ssh esep-mini ~/Developer/Empire_State_Events_Pipeline_Take_3/.venv/bin/python - < .claude/scripts/slack_connect.py
"""
import json
import os
import ssl
import sys
import urllib.parse
import urllib.request

PRIVATE = os.path.expanduser(os.environ.get("ESEP_PRIVATE") or "~/Developer/esep-private")
TOKEN_FILE = os.path.join(PRIVATE, "slack-bot-token")
OUT = os.path.join(PRIVATE, "slack.json")
NEEDED = {"chat:write", "im:write", "im:history", "reactions:read", "users:read"}

try:
    import certifi
    TLS = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    TLS = ssl.create_default_context()


def call(tok, method, **params):
    data = urllib.parse.urlencode(params).encode() if params else None
    req = urllib.request.Request(f"https://slack.com/api/{method}", data=data,
                                 headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=30, context=TLS) as r:
        scopes = set((r.headers.get("x-oauth-scopes") or "").replace(" ", "").split(",")) - {""}
        body = json.load(r)
    if not body.get("ok"):
        raise SystemExit(f"FAIL: Slack {method}: {body.get('error')}")
    return body, scopes


def main():
    if not os.path.exists(TOKEN_FILE):
        raise SystemExit(f"FAIL: no token at {TOKEN_FILE}")
    if oct(os.stat(TOKEN_FILE).st_mode & 0o777) != "0o600":
        os.chmod(TOKEN_FILE, 0o600)
    tok = open(TOKEN_FILE).read().strip()
    if not tok.startswith("xoxb-"):
        raise SystemExit("FAIL: that is not a bot token (it should start with xoxb-). Copy the Bot User OAuth Token.")
    me, scopes = call(tok, "auth.test")
    missing = NEEDED - scopes
    if missing:
        raise SystemExit(f"FAIL: the app is missing scopes {sorted(missing)}; reinstall it from the manifest")
    owners, cursor = [], ""
    while True:
        page, _ = call(tok, "users.list", limit=200, **({"cursor": cursor} if cursor else {}))
        owners += [u for u in page.get("members", []) if u.get("is_primary_owner") and not u.get("is_bot")
                   and not u.get("deleted")]
        cursor = (page.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    if len(owners) != 1:
        raise SystemExit(f"FAIL: expected one primary owner, found {len(owners)}; tell the session which user is Alex")
    alex = owners[0]["id"]
    dm, _ = call(tok, "conversations.open", users=alex)
    ch = dm["channel"]["id"]
    call(tok, "chat.postMessage", channel=ch,
         text="ESEP is connected. News digests (06:30, 12:00, 17:00) will arrive here. "
              "React to an item with ✅ act, 👀 knew it or 🔇 noise: feedback only, it creates no task. "
              "Thread replies aren't read yet (ADR-19).")
    old = os.umask(0o077)
    try:
        with open(OUT, "w") as f:
            json.dump({"team": me.get("team"), "team_id": me.get("team_id"), "bot_user": me.get("user_id"),
                       "alex_user": alex, "dm_channel": ch}, f)
    finally:
        os.umask(old)
    print(f"OK: Slack bot '{me.get('user')}' in {me.get('team')} can DM you (test message sent). Saved {OUT}")


if __name__ == "__main__":
    main()
