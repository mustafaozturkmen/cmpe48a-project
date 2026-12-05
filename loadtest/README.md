# Load test (placeholder)

Locust scenarios: `Browser` (anonymous schedule polling), `Buyer` (register/login/purchase),
`Viewer` (watch token, HLS fetch, live stats). Currently stubs.

    pip install locust
    locust -f loadtest/locustfile.py --host http://localhost:8080
