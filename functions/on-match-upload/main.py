"""90+ on-match-upload (skeleton).

Fires when an object lands in the media bucket. Will tell the api that a
match (video + stats file) is ready: POST {API_BASE_URL}/api/match-ready
with the X-Match-Ready-Secret header. Logic is added with the api.
"""
import json

import functions_framework


@functions_framework.cloud_event
def on_match_upload(cloud_event):
    data = cloud_event.data
    print(json.dumps({"event": "object_finalized", "bucket": data.get("bucket"), "name": data.get("name")}))
