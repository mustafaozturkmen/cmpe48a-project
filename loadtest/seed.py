#!/usr/bin/env python3
"""Register N load-test accounts up front (no sign-up load during the tests).

Usage: python3 loadtest/seed.py --host http://localhost:8080 --n 300   (writes loadtest/.accounts-local.csv)
       python3 loadtest/seed.py --host http://<ingress ip> --n 1000      (writes loadtest/.accounts-gcp.csv)
Appends to the CSV (email,password), which is gitignored; reruns only add the missing ones.
Emails are lt-<tag>-<i>@example.com, the tag keeps local and GCP accounts apart. Stdlib only.
"""
import argparse
import concurrent.futures as cf
import csv
import json
import os
import secrets
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def post(host, path, body):
    req = urllib.request.Request(host.rstrip("/") + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--tag", default=None, help="default: local for localhost, else gcp")
    ap.add_argument("--out", default=None, help="default: loadtest/.accounts-<tag>.csv")
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args()
    if not a.tag:
        a.tag = "local" if ("localhost" in a.host or "127.0.0.1" in a.host) else "gcp"
    a.out = a.out or os.path.join(HERE, f".accounts-{a.tag}.csv")

    have = {}
    if os.path.exists(a.out):
        with open(a.out, newline="") as f:
            have = {r["email"]: r["password"] for r in csv.DictReader(f)}
    want = [f"lt-{a.tag}-{i:05d}@example.com" for i in range(a.n)]
    todo = [e for e in want if e not in have]
    print(f"{len(have)} accounts on file, registering {len(todo)} at {a.host}")

    def one(email):
        pw = secrets.token_urlsafe(12)
        st = post(a.host, "/api/auth/register", {"email": email, "password": pw, "display_name": "Load Test"})
        return email, pw, st

    ok = taken = bad = 0
    new_file = not os.path.exists(a.out)
    with open(a.out, "a", newline="") as f, cf.ThreadPoolExecutor(a.threads) as ex:
        os.chmod(a.out, 0o600)
        w = csv.writer(f)
        if new_file:
            w.writerow(["email", "password"])
        for email, pw, st in ex.map(one, todo):
            if st == 201:
                w.writerow([email, pw])
                ok += 1
            elif st == 409:
                taken += 1            # registered earlier with a password we no longer have: skip it
            else:
                bad += 1
    print(f"registered {ok}, already taken {taken}, failed {bad}; file: {a.out}")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
