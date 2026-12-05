#!/usr/bin/env bash
# locust-vm startup: Python venv with Locust. Test scripts are copied in by the experiment script.
set -euo pipefail
if [ ! -x /opt/locust/bin/locust ]; then
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-venv
  python3 -m venv /opt/locust
  /opt/locust/bin/pip install -q locust
fi
echo "locust-vm ready"
