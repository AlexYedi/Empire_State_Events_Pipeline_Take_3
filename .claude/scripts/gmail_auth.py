#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["certifi"]
# ///
"""gmail_auth — one-time read-only Gmail consent for the email channel (YED-571, ADR-18).

Runs on the LAPTOP (the mini has no browser and Alex isn't at it). It:
  1. reads the OAuth client JSON (default: from the mini, over `ssh esep-mini`, never copied to the laptop disk);
  2. opens a browser for Google's consent screen with the ONE scope `gmail.readonly` (PKCE, loopback redirect);
  3. refuses the grant unless Google returned exactly that scope (no write scope can slip in);
  4. checks the grant with one read (`users/me/profile`) and prints only "profile OK", never the address;
  5. with --push HOST: streams the token over ssh into ~/Developer/esep-private/gmail-token.json on HOST
     (umask 077, then chmod 600). No laptop copy is ever written. With --out PATH it writes a local file instead.

The token file holds the refresh token, the scope and the date only. The client secret stays in the client JSON.
Stdlib only, so `uv run` needs nothing installed.

  uv run .claude/scripts/gmail_auth.py --push esep-mini
  python3 .claude/scripts/gmail_auth.py --selftest
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import http.server
import json
import os
import secrets
import shlex
import socket
import ssl
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

try:  # python.org macOS builds ship without root certificates; certifi's bundle makes the token exchange verify
    import certifi
    _TLS = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _TLS = ssl.create_default_context()

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
PROFILE = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
MINI_PRIVATE = "~/Developer/esep-private"
DEFAULT_CLIENT = f"esep-mini:{MINI_PRIVATE}/gmail-oauth-client.json"
TOKEN_NAME = "gmail-token.json"


def read_client(spec: str) -> dict:
    """`host:path` reads over ssh (stdout only, nothing lands on this disk); a bare path reads a local file."""
    if ":" in spec and not os.path.exists(spec):
        host, path = spec.split(":", 1)
        rpath = path if path.startswith("~/") and shlex.quote(path[2:]) == path[2:] else shlex.quote(path)
        raw = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, f"cat {rpath}"],
                             capture_output=True, text=True, timeout=60)
        if raw.returncode != 0:
            raise SystemExit(f"could not read the client JSON on {host} (exit {raw.returncode}): {raw.stderr.strip()[:200]}")
        text = raw.stdout
    else:
        text = open(os.path.expanduser(spec), encoding="utf-8").read()
    return parse_client(text)


def parse_client(text: str) -> dict:
    d = json.loads(text)
    c = d.get("installed") or d.get("web")
    if not c or not c.get("client_id") or not c.get("client_secret"):
        raise SystemExit("client JSON has no installed.client_id / client_secret (download a Desktop app client)")
    if "installed" not in d:
        raise SystemExit("client JSON is a 'web' client; create a 'Desktop app' OAuth client instead")
    return {"client_id": c["client_id"], "client_secret": c["client_secret"], "token_uri": c.get("token_uri") or TOKEN_URI}


def pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def auth_url(client_id: str, redirect: str, challenge: str, state: str) -> str:
    q = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
         "access_type": "offline", "prompt": "consent", "code_challenge": challenge,
         "code_challenge_method": "S256", "state": state, "include_granted_scopes": "false"}
    return AUTH_URI + "?" + urllib.parse.urlencode(q)


def check_scope(granted: str) -> None:
    """Exactly gmail.readonly. Anything more (a write scope, an old grant merged in) is refused."""
    got = set((granted or "").split())
    if got != {SCOPE}:
        raise SystemExit(f"refused: Google granted {sorted(got) or 'no scope'}; this channel takes gmail.readonly only. "
                         "Revoke the grant at myaccount.google.com > Security > third-party access, then rerun.")


def wait_for_code(state: str, port: int, timeout_s: int = 300) -> str:
    box: dict = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if not ({"code", "error", "state"} & set(q)):      # /favicon.ico and other stray hits: ignore
                self.send_response(404)
                self.end_headers()
                return
            if q.get("state", [""])[0] != state:
                box["error"] = "state mismatch"
            elif "error" in q:
                box["error"] = q["error"][0]
            elif "code" in q:
                box["code"] = q["code"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Done. You can close this tab and go back to the terminal.")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", port), H)
    srv.timeout = 2
    t0 = dt.datetime.now()
    while "code" not in box and "error" not in box:
        srv.handle_request()
        if (dt.datetime.now() - t0).total_seconds() > timeout_s:
            raise SystemExit("timed out waiting for the browser consent (5 min)")
    srv.server_close()
    if "error" in box:
        raise SystemExit(f"consent failed: {box['error']}")
    return box["code"]


def post_form(url: str, data: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=_TLS) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode())
        except ValueError:
            body = {}
        raise SystemExit(f"token endpoint said {e.code}: {body.get('error')} {body.get('error_description', '')}") from None


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def token_doc(refresh_token: str, scope: str) -> dict:
    return {"refresh_token": refresh_token, "scope": scope, "created": dt.date.today().isoformat(),
            "note": "read-only Gmail grant for the email channel (YED-571, ADR-18); client secret lives in the client JSON"}


def push(host: str, doc: dict) -> None:
    """Stream over ssh: the token never touches this disk."""
    dest = f"{MINI_PRIVATE}/{TOKEN_NAME}"
    cmd = (f"umask 077 && mkdir -p {MINI_PRIVATE} && cat > {dest}.tmp && mv {dest}.tmp {dest} && chmod 600 {dest} "
           f"&& ls -l {dest} | awk '{{print $1, $NF}}'")
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, cmd],
                       input=json.dumps(doc), capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise SystemExit(f"push to {host} failed (exit {r.returncode}): {r.stderr.strip()[:200]}")
    print(f"token on {host}: {r.stdout.strip()}")


def run(a) -> int:
    client = read_client(a.client)
    verifier, challenge = pkce()
    state = secrets.token_urlsafe(24)
    port = free_port()
    redirect = f"http://127.0.0.1:{port}/"
    url = auth_url(client["client_id"], redirect, challenge, state)
    print("Opening the Google consent screen (read-only Gmail). If no browser opens, paste this URL:\n" + url)
    threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    code = wait_for_code(state, port)
    tok = post_form(client["token_uri"], {"code": code, "client_id": client["client_id"],
                                          "client_secret": client["client_secret"], "redirect_uri": redirect,
                                          "grant_type": "authorization_code", "code_verifier": verifier})
    check_scope(tok.get("scope", ""))
    if not tok.get("refresh_token"):
        raise SystemExit("Google returned no refresh token; revoke the old grant and rerun (prompt=consent was sent)")
    req = urllib.request.Request(PROFILE, headers={"Authorization": f"Bearer {tok['access_token']}"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=_TLS) as r:
            prof = json.load(r)
    except urllib.error.HTTPError as e:  # Google's reason (e.g. Gmail API not enabled), never the token
        try:
            msg = json.load(e).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        raise SystemExit(f"profile read failed: HTTP {e.code}. {msg}".strip())
    if not prof.get("historyId"):
        raise SystemExit("profile read returned no historyId; the grant does not work")
    print("profile OK (read-only grant works)")
    doc = token_doc(tok["refresh_token"], tok["scope"])
    if a.push:
        push(a.push, doc)
    else:
        out = os.path.expanduser(a.out)
        old = os.umask(0o077)
        try:
            with open(out, "w", encoding="utf-8") as f:
                json.dump(doc, f)
        finally:
            os.umask(old)
        os.chmod(out, 0o600)
        print(f"token written to {out} (mode 600)")
    print("OK: read-only Gmail token installed")
    return 0


def selftest() -> bool:
    ok = True

    def t(name, cond):
        nonlocal ok
        ok &= bool(cond)
        print(("ok  " if cond else "FAIL"), name)

    v, c = pkce()
    t("pkce: S256 challenge of the verifier",
      c == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode() and 43 <= len(v) <= 128)
    u = urllib.parse.parse_qs(urllib.parse.urlsplit(auth_url("cid", "http://127.0.0.1:1/", c, "st")).query)
    t("auth url: one scope, offline, consent, S256", u["scope"] == [SCOPE] and u["access_type"] == ["offline"]
      and u["prompt"] == ["consent"] and u["code_challenge_method"] == ["S256"])
    for granted, good in ((SCOPE, True), (SCOPE + " https://www.googleapis.com/auth/gmail.modify", False),
                          ("https://www.googleapis.com/auth/gmail.modify", False), ("", False)):
        try:
            check_scope(granted)
            res = True
        except SystemExit:
            res = False
        t(f"scope check {'accepts' if good else 'refuses'} {granted[-30:] or 'empty'}", res == good)
    try:
        parse_client(json.dumps({"web": {"client_id": "a", "client_secret": "b"}}))
        t("web client refused", False)
    except SystemExit:
        t("web client refused", True)
    cl = parse_client(json.dumps({"installed": {"client_id": "a", "client_secret": "b"}}))
    t("installed client parsed, default token uri", cl["token_uri"] == TOKEN_URI)
    d = token_doc("r", SCOPE)
    t("token doc carries no client secret", "client_secret" not in d and set(d) == {"refresh_token", "scope", "created", "note"})
    print("selftest", "PASS" if ok else "FAIL")
    return ok


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--client", default=DEFAULT_CLIENT, help=f"client JSON, local path or host:path (default {DEFAULT_CLIENT})")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--push", metavar="HOST", help="stream the token to HOST:~/Developer/esep-private over ssh")
    g.add_argument("--out", help="write the token to this local path instead (only when running ON the machine that uses it)")
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args(argv)
    if a.selftest:
        return 0 if selftest() else 1
    if not a.push and not a.out:
        p.error("give --push HOST (normal: the token goes to the mini) or an explicit --out PATH")
    return run(a)


if __name__ == "__main__":
    sys.exit(main())
