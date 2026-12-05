"""90+ on-match-upload (CloudEvent google.cloud.storage.object.v1.finalized).

meta.json is uploaded last, so its arrival means the match is complete: read meta.json and events.json
from the same prefix and POST them to the api's /api/internal/match-ready. Everything else is ignored.
Works against fake-gcs locally via STORAGE_EMULATOR_HOST.
"""
import json
import os
import re

import functions_framework
import requests
from google.api_core.exceptions import NotFound
from google.cloud import storage

META_RE = re.compile(r"matches/([a-z0-9-]+)/meta\.json")  # used with fullmatch
TIMEOUT_S = 30


def _reject_constant(name: str):
    raise ValueError(f"non-finite number {name}")  # NaN/Infinity count as invalid JSON


def _load_json(raw: bytes):
    return json.loads(raw, parse_constant=_reject_constant)


def _client() -> storage.Client:
    if os.environ.get("STORAGE_EMULATOR_HOST"):
        from google.auth.credentials import AnonymousCredentials

        return storage.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT", "local"),
                              credentials=AnonymousCredentials())
    return storage.Client()


@functions_framework.cloud_event
def on_match_upload(cloud_event):
    data = cloud_event.data
    bucket_name, name = data.get("bucket"), data.get("name", "")
    m = META_RE.fullmatch(name)
    if not m:
        print(json.dumps({"event": "ignored", "bucket": bucket_name, "name": name}))
        return

    slug = m.group(1)
    bucket = _client().bucket(bucket_name)
    try:
        meta_raw = bucket.blob(name).download_as_bytes()
    except NotFound:  # deleted/overwritten before we read it: nothing to retry
        print(json.dumps({"event": "meta_missing", "name": name}))
        return
    try:
        meta = _load_json(meta_raw)
        try:
            events = _load_json(bucket.blob(f"matches/{slug}/events.json").download_as_bytes())
        except NotFound:
            events = []
    except ValueError as exc:  # bad content: retrying won't help (spec C16)
        print(json.dumps({"event": "invalid_json", "name": name, "error": str(exc)}))
        return
    if not isinstance(meta, dict) or meta.get("slug") != slug:
        print(json.dumps({"event": "slug_mismatch", "name": name,
                          "meta_slug": meta.get("slug") if isinstance(meta, dict) else None}))
        return

    resp = requests.post(
        f"{os.environ['API_BASE_URL'].rstrip('/')}/api/internal/match-ready",
        json={"meta": meta, "events": events},
        headers={"X-Internal-Secret": os.environ["INTERNAL_SECRET"]},
        timeout=TIMEOUT_S,
    )
    print(json.dumps({"event": "match_ready", "slug": slug, "status": resp.status_code, "body": resp.text[:500]}))
    if resp.status_code >= 500:
        resp.raise_for_status()  # server-side problem: fail so the trigger retries (connection errors raise too)
