"""90+ broadcast-scheduler (skeleton).

Called every 5 minutes by Cloud Scheduler. Will (1) ask the api to extend
the broadcast schedule and (2) start origin-vm if it is not running.
Logic is added with the api.
"""
import json

import functions_framework


@functions_framework.http
def broadcast_tick(request):
    print(json.dumps({"event": "broadcast_tick"}))
    return ("ok", 200)
