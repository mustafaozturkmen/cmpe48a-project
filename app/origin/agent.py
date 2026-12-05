"""TODO (placeholder): origin agent.

Polls the api for upcoming broadcasts and only LOGS what it would start.
Real version: for each broadcast, run ffmpeg (-re, -c copy, HLS 2 s segments, window 6)
into /var/www/hls/<broadcast_id>/ and report started/finished to the api.
"""
import os
import time

import requests

API = os.environ.get("API_BASE_URL", "http://api:8000").rstrip("/")
SECRET = os.environ.get("INTERNAL_SECRET", "")
seen = set()

while True:
    try:
        r = requests.get(f"{API}/api/internal/broadcasts/upcoming",
                         headers={"X-Internal-Secret": SECRET}, timeout=5)
        r.raise_for_status()
        for b in r.json():
            if b["id"] not in seen:
                seen.add(b["id"])
                print(f"[agent TODO] would start ffmpeg for broadcast {b['id']} "
                      f"({b['slug']}) at {b['starts_at']}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[agent] poll failed: {e}", flush=True)
    time.sleep(5)
