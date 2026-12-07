"""Google sign-in for the Gmail copy, with the narrowest scopes that work.

  source account: gmail.readonly + calendar.readonly  (read mail and calendar; can't send,
                  delete or change anything)
  shared account: gmail.insert + calendar.events  (add messages, which it can't read
                  back; add and update events on its own calendar)

Standard library only. You need a Google Cloud OAuth client of type
"Desktop app" (see docs/gmail.md), saved as ~/.config/sieve/google_client.json
or wherever SIEVE_GOOGLE_CLIENT points.

Sign-in opens your browser once per account. The refresh token is kept in the
macOS Keychain (service "gmail-oauth", account = the address). The sign-in
refuses to save a token for any account other than the one asked for.

  gmail_oauth.py signin <address> read|insert
  gmail_oauth.py signout <address>
"""
import base64, hashlib, random, http.server, json, os, secrets, subprocess, sys, threading, time, urllib.error
import urllib.parse, urllib.request, webbrowser

SCOPES = {"read": "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/calendar.readonly",
          "insert": "https://www.googleapis.com/auth/gmail.insert https://www.googleapis.com/auth/calendar.events"}
CLIENT = os.environ.get("SIEVE_GOOGLE_CLIENT", os.path.expanduser("~/.config/sieve/google_client.json"))
API = "https://gmail.googleapis.com/gmail/v1/users/me"
_tokens = {}


def client():
    if not os.path.exists(CLIENT):
        sys.exit(f"No OAuth client at {CLIENT}. See docs/gmail.md, step 1.")
    c = json.load(open(CLIENT))
    c = c.get("installed") or c.get("web") or c
    return c["client_id"], c["client_secret"]


def _keychain_get(account):
    r = subprocess.run(["security", "find-generic-password", "-s", "gmail-oauth", "-a", account, "-w"],
                       capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


def _keychain_set(account, value):
    subprocess.run(["security", "add-generic-password", "-U", "-s", "gmail-oauth", "-a", account,
                    "-w", json.dumps(value)], check=True, capture_output=True)


def _post(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"Google said {e.code}: {e.read().decode()[:500]}")


def signin(account, kind):
    cid, secret = client()
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(16)
    got = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] == state:
                got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<p>Signed in. You can close this tab.</p>")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{srv.server_port}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": redirect, "response_type": "code",
        "scope": f"openid email {SCOPES[kind]}", "access_type": "offline", "prompt": "consent",
        "login_hint": account, "state": state, "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()})
    print(f"Opening your browser to sign in as {account} ({kind} access).\nIf it doesn't open, visit:\n{url}\n")
    webbrowser.open(url)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    while "code" not in got and "error" not in got:
        time.sleep(0.3)
    srv.shutdown()
    if "error" in got:
        sys.exit(f"Sign-in stopped: {got['error']}")
    tok = _post("https://oauth2.googleapis.com/token", {
        "code": got["code"], "client_id": cid, "client_secret": secret, "redirect_uri": redirect,
        "grant_type": "authorization_code", "code_verifier": verifier})
    claims = json.loads(base64.urlsafe_b64decode(tok["id_token"].split(".")[1] + "=="))
    if claims.get("email", "").lower() != account.lower():
        sys.exit(f"You signed in as {claims.get('email')}, not {account}. Nothing saved; run it again "
                 f"and pick {account} in the account chooser.")
    missing = [sc for sc in SCOPES[kind].split() if sc not in tok.get("scope", "")]
    if missing:
        sys.exit(f"Google didn't grant {', '.join(missing)}. Run it again and tick every box on the consent screen.")
    _keychain_set(account, {"refresh_token": tok["refresh_token"], "kind": kind})
    print(f"Saved. {account} can now be used with {kind} access.")


def token(account, kind):
    """A fresh access token, signing in first if there's none saved for this kind."""
    if account in _tokens and _tokens[account][1] > time.time() + 60:
        return _tokens[account][0]
    saved = _keychain_get(account)
    if not saved or saved.get("kind") != kind:
        sys.exit(f"{account} isn't signed in for {kind} access. Run: gmail_oauth.py signin {account} {kind}")
    cid, secret = client()
    tok = _post("https://oauth2.googleapis.com/token", {
        "refresh_token": saved["refresh_token"], "client_id": cid, "client_secret": secret,
        "grant_type": "refresh_token"})
    _tokens[account] = (tok["access_token"], time.time() + tok.get("expires_in", 3600))
    return tok["access_token"]


def call(account, kind, path, params=None, body=None, headers=None, url=None):
    """One Gmail API call with backoff on rate limits."""
    u = (url or API + path) + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    for attempt in range(12):
        h = {"Authorization": f"Bearer {token(account, kind)}", **(headers or {})}
        req = urllib.request.Request(u, data=body, headers=h, method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 503) or (e.code == 403 and b"rateLimit" in (detail := e.read())):
                time.sleep(min(2 ** attempt, 60) + random.random())  # jitter, so parallel reads don't retry in step
                continue
            raise RuntimeError(f"Gmail API {e.code} on {path}: {(detail if e.code == 403 else e.read()).decode()[:400]}")
        except (urllib.error.URLError, TimeoutError, ConnectionError):  # dropped or timed-out connection
            time.sleep(min(2 ** attempt, 60) + random.random())
            continue
    raise RuntimeError(f"Gmail API kept rate-limiting {path}")


def signout(account):
    subprocess.run(["security", "delete-generic-password", "-s", "gmail-oauth", "-a", account], capture_output=True)
    print(f"Removed the saved sign-in for {account}. Also remove the app at myaccount.google.com/connections.")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "signin" and len(sys.argv) == 4 and sys.argv[3] in SCOPES:
        signin(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 3 and sys.argv[1] == "signout":
        signout(sys.argv[2])
    else:
        sys.exit(__doc__)
