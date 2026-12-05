"""PLACEHOLDER locustfile for 90+ (TODO: implement tasks).

Run: locust -f loadtest/locustfile.py --host http://localhost:8080
"""
from locust import HttpUser, task, between


class Browser(HttpUser):
    """Anonymous visitor polling the schedule."""
    weight = 6
    wait_time = between(1, 3)

    @task
    def schedule(self):
        self.client.get("/api/schedule")  # TODO: also catalog, frontend index


class Buyer(HttpUser):
    """Registers, logs in, buys a ticket."""
    weight = 2
    wait_time = between(2, 5)

    @task
    def noop(self):
        pass  # TODO: register -> login -> purchase


class Viewer(HttpUser):
    """Holds a ticket, gets a watch token, pulls HLS + live stats."""
    weight = 2
    wait_time = between(1, 2)

    @task
    def noop(self):
        pass  # TODO: token -> index.m3u8 + segments -> /stats/broadcasts/{id}
