"""Add people to 2 of Me's Privacy list (POST /v1/kept-out), all channels.

Usage: twoofme_keepout.py <email-or-linkedin> ... [--for-real]
Without --for-real it sends validate_only, so nothing is deleted.
"""
import json, subprocess, sys, time, urllib.error, urllib.request

real = "--for-real" in sys.argv
people = [a for a in sys.argv[1:] if a != "--for-real"]
key = subprocess.run(["security", "find-generic-password", "-s", "2ofme-api", "-w"],
                     capture_output=True, text=True, check=True).stdout.strip()
for p in people:
    body = json.dumps({"person": p, "validate_only": not real}).encode()
    while True:
        req = urllib.request.Request("https://api.get2ofme.com/v1/kept-out", data=body, method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                print(("KEPT OUT" if real else "VALID"), p, json.dumps(json.load(r))[:600])
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(int(e.headers.get("Retry-After", "10")))
                continue
            print("HTTP", e.code, p, e.read().decode()[:600])
            break
