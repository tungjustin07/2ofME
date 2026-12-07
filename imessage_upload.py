"""Send upload.json to 2 of Me's POST /v1/conversations, 100 chats per call.

Usage: imessage_upload.py <dir with upload.json> [--for-real]
Without --for-real it sends validate_only, so 2 of Me checks everything and saves nothing.
The key is read from the macOS Keychain (service "2ofme-api").
"""
import json, os, subprocess, sys, time, urllib.error, urllib.request

d = sys.argv[1]
real = "--for-real" in sys.argv
key = subprocess.run(["security", "find-generic-password", "-s", "2ofme-api", "-w"],
                     capture_output=True, text=True, check=True).stdout.strip()
chats = json.load(open(os.path.join(d, "upload.json")))
results = []
for i in range(0, len(chats), 100):
    body = json.dumps({"conversations": chats[i:i + 100], "validate_only": not real}).encode()
    while True:
        req = urllib.request.Request("https://api.get2ofme.com/v1/conversations", data=body, method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                results.append(json.load(r))
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(int(e.headers.get("Retry-After", "10")))
                continue
            print("HTTP", e.code, e.read().decode()[:2000])
            sys.exit(1)
name = "upload_result.json" if real else "validate_result.json"
json.dump(results, open(os.path.join(d, name), "w"), ensure_ascii=False, indent=1)
print(("SENT" if real else "VALIDATED"), json.dumps(results)[:1500])
