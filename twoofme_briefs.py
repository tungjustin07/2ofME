"""Write a 2 of Me brief for every person, through the 2 of Me API.

Step 1 lists everyone: GET /v1/people has no cursor and returns at most 100,
so it searches name prefixes ("a", "b", ... then "ab", "ac" ...) and goes one
letter deeper wherever `more` says a prefix overflowed.
Step 2 looks each person up (GET /v1/people/{id}), which makes 2 of Me write
their brief if it's missing or stale. Anyone whose brief is still being
written gets looked up again at the end.

The key is read from the macOS Keychain (service "2ofme-api"), never from a file.
Results go to people.jsonl / briefs.jsonl next to this script; re-running skips
people already done.
"""
import json, os, string, subprocess, sys, time, urllib.parse, urllib.request, urllib.error

BASE = "https://api.get2ofme.com/v1"
HERE = os.path.dirname(os.path.abspath(__file__))
PEOPLE = os.path.join(HERE, "people.jsonl")
BRIEFS = os.path.join(HERE, "briefs.jsonl")
KEY = subprocess.run(["security", "find-generic-password", "-s", "2ofme-api", "-w"],
                     capture_output=True, text=True, check=True).stdout.strip()
MIN_GAP = 1.05  # 60 calls/min across all keys
_last = 0.0


def get(path, **params):
    global _last
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    while True:
        wait = MIN_GAP - (time.time() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.time()
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {KEY}"})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(int(e.headers.get("Retry-After", "10")))
                continue
            if e.code >= 500:
                time.sleep(5)
                continue
            raise


def people_list(resp):
    return resp.get("people", resp if isinstance(resp, list) else [])


def enumerate_people(target):
    # The list caps at 25 per call whatever `limit` says, with no paging.
    # Phase 1: every two-character prefix. Phase 2: one letter deeper on the
    # prefixes that overflowed, but stop going deeper down a branch as soon as
    # it turns up nobody new, and stop entirely once `target` people are found.
    found = {}
    overflow = []

    def run(q):
        resp = get("/people", query=q, limit=100)
        new = 0
        for p in people_list(resp):
            pid = p.get("person") or p.get("id")
            if pid not in found:
                found[pid] = p
                new += 1
        return resp.get("more", 0) > 0, new

    for a in string.ascii_lowercase + string.digits:
        for b in string.ascii_lowercase + string.digits:
            more, _ = run(a + b)
            if more:
                overflow.append(a + b)
        print(f"phase 1 {a}*: total {len(found)}, {len(overflow)} overflowed", flush=True)
    queue = list(overflow)
    while queue and len(found) < target:
        q = queue.pop(0)
        for c in string.ascii_lowercase + " ":
            more, new = run(q + c)
            if more and new and len(q) < 4:
                queue.append(q + c)
        print(f"phase 2 {q!r}: total {len(found)}, {len(queue)} queued", flush=True)
    with open(PEOPLE, "w") as f:
        for p in found.values():
            f.write(json.dumps(p) + "\n")
    return list(found.values())


def brief_status(person):
    b = person.get("brief") or {}
    return b.get("status", "")


def main():
    if os.path.exists(PEOPLE) and "--relist" not in sys.argv:
        people = [json.loads(l) for l in open(PEOPLE)]
    else:
        people = enumerate_people(target=int(os.environ.get("TARGET", "2986")))
    done = {}
    if os.path.exists(BRIEFS):
        for l in open(BRIEFS):
            d = json.loads(l)
            done[d["_id"]] = d
    pending = [p for p in people
               if (p.get("person") or p.get("id")) not in done
               or brief_status(done[p.get("person") or p.get("id")]) == "being written"]
    print(f"{len(people)} people, {len(pending)} to look up", flush=True)
    for rnd in range(3):
        retry = []
        with open(BRIEFS, "a") as f:
            for i, p in enumerate(pending, 1):
                pid = p.get("person") or p.get("id")
                try:
                    d = get("/people/" + urllib.parse.quote(pid, safe=""))
                except urllib.error.HTTPError as e:
                    d = {"error": e.code}
                d["_id"] = pid
                f.write(json.dumps(d) + "\n")
                f.flush()
                if brief_status(d) == "being written":
                    retry.append(p)
                if i % 50 == 0:
                    print(f"round {rnd + 1}: {i}/{len(pending)}", flush=True)
        if not retry:
            break
        print(f"{len(retry)} still being written; waiting 2 min", flush=True)
        time.sleep(120)
        pending = retry
    print("done", flush=True)


if __name__ == "__main__":
    main()
