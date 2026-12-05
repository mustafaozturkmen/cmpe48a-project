#!/bin/sh
nginx &
exec python -u /app/agent.py
