"""90+ budget guard.

Triggered by every Cloud Billing budget notification (Pub/Sub). When the
credit-guard budget's cost reaches (budget - margin), it:
  1. stops every VM labelled stop-on-budget=true
  2. turns off autoscaling on the GKE node pool and resizes it to 0 nodes
Nothing is deleted, so `terraform apply` / scripts bring everything back.
"""
import base64
import json
import os

import functions_framework
from google.cloud import compute_v1, container_v1

PROJECT = os.environ["PROJECT_ID"]
ZONE = os.environ["ZONE"]
CLUSTER = os.environ["CLUSTER"]
NODE_POOL = os.environ["NODE_POOL"]
GUARD_BUDGET = os.environ["GUARD_BUDGET_NAME"]
MARGIN = float(os.environ["GUARD_MARGIN_AMOUNT"])
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"


def _stop_vms() -> list[str]:
    client = compute_v1.InstancesClient()
    stopped = []
    for vm in client.list(project=PROJECT, zone=ZONE, filter="labels.stop-on-budget=true"):
        if vm.status in ("RUNNING", "STAGING", "PROVISIONING"):
            if not DRY_RUN:
                client.stop(project=PROJECT, zone=ZONE, instance=vm.name)
            stopped.append(vm.name)
    return stopped


def _scale_gke_to_zero() -> None:
    client = container_v1.ClusterManagerClient()
    name = f"projects/{PROJECT}/locations/{ZONE}/clusters/{CLUSTER}/nodePools/{NODE_POOL}"
    if DRY_RUN:
        return
    # Autoscaling off first, otherwise it would scale the pool back up to min_node_count.
    op = client.set_node_pool_autoscaling(
        request={"name": name, "autoscaling": container_v1.NodePoolAutoscaling(enabled=False)}
    )
    _wait(client, op)
    client.set_node_pool_size(request={"name": name, "node_count": 0})


def _wait(client, op) -> None:
    import time

    op_name = f"projects/{PROJECT}/locations/{ZONE}/operations/{op.name}"
    for _ in range(60):
        if client.get_operation(request={"name": op_name}).status == container_v1.Operation.Status.DONE:
            return
        time.sleep(5)


@functions_framework.cloud_event
def budget_guard(cloud_event):
    msg = cloud_event.data["message"]
    data = json.loads(base64.b64decode(msg["data"]).decode())
    attrs = msg.get("attributes", {})
    name = data.get("budgetDisplayName", "")
    cost = float(data.get("costAmount", 0))
    budget = float(data.get("budgetAmount", 0))
    print(json.dumps({"budget": name, "cost": cost, "amount": budget, "attrs": attrs, "dry_run": DRY_RUN}))

    if name != GUARD_BUDGET or budget <= 0:
        return
    if cost < budget - MARGIN:
        return

    stopped = _stop_vms()
    _scale_gke_to_zero()
    print(json.dumps({"action": "SHUTDOWN", "stopped_vms": stopped, "gke_pool": NODE_POOL, "dry_run": DRY_RUN}))
