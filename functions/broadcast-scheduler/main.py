"""90+ broadcast-scheduler (HTTP, called every 5 minutes by Cloud Scheduler).

1. GET the schedule state from the api, plan new broadcasts, POST them to the api.
2. If ORIGIN_VM is set, start/resume that VM when it is TERMINATED/STOPPED/SUSPENDED (watchdog; skipped
   locally). The watchdog runs first and independently of the api (spec C16).
"""
import json
import os
import random
from datetime import datetime, timezone

import functions_framework
import requests

from scheduler import plan_broadcasts

TIMEOUT_S = 15


def _dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _extend_schedule() -> dict:
    base = os.environ["API_BASE_URL"].rstrip("/")
    headers = {"X-Internal-Secret": os.environ["INTERNAL_SECRET"]}
    state = requests.get(f"{base}/api/internal/schedule/state", headers=headers, timeout=TIMEOUT_S)
    state.raise_for_status()
    state = state.json()

    broadcasts = [{"match_id": b["match_id"], "starts_at": _dt(b["starts_at"]), "ends_at": _dt(b["ends_at"])}
                  for b in state["broadcasts"]]
    matches = [{"id": m["id"], "duration_s": m["duration_s"]} for m in state["matches"]]
    plan = plan_broadcasts(_dt(state["now"]), matches, broadcasts, random.Random())
    if not plan:
        return {"created": 0, "rejected": 0}

    body = {"broadcasts": [{"match_id": p["match_id"], "starts_at": p["starts_at"].isoformat()} for p in plan]}
    resp = requests.post(f"{base}/api/internal/schedule/extend", json=body, headers=headers, timeout=TIMEOUT_S)
    resp.raise_for_status()
    result = resp.json()
    if result["rejected"]:
        print(json.dumps({"event": "extend_rejected", "rejected": result["rejected"]}))
    return {"created": len(result["created"]), "rejected": len(result["rejected"])}


def _origin_watchdog() -> str | None:
    vm = os.environ.get("ORIGIN_VM", "")
    if not vm:
        return None
    from google.cloud import compute_v1  # only needed on GCP

    project, zone = os.environ["PROJECT_ID"], os.environ["ZONE"]
    client = compute_v1.InstancesClient()
    status = client.get(project=project, zone=zone, instance=vm).status
    if status in ("TERMINATED", "STOPPED"):
        client.start(project=project, zone=zone, instance=vm)
        return f"started (was {status})"
    if status == "SUSPENDED":
        client.resume(project=project, zone=zone, instance=vm)
        return "resumed (was SUSPENDED)"
    return status


@functions_framework.http
def broadcast_tick(request):
    try:
        origin = _origin_watchdog()
    except Exception as exc:  # noqa: BLE001 - never let the watchdog block scheduling
        origin = f"error: {exc}"

    try:
        body, status = _extend_schedule(), 200
    except requests.RequestException as exc:  # api unreachable, timed out or returned an error status
        body, status = {"error": f"api: {exc.__class__.__name__}: {exc}"}, 502
    print(json.dumps({"event": "broadcast_tick", "status": status, **body, "origin_vm": origin}))
    return (json.dumps(body), status, {"Content-Type": "application/json"})
