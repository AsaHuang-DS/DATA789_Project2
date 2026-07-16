#!/usr/bin/env bash
# Zero-downtime evidence generator for the blue-green switch.
#
# Run this in ONE terminal, then run `deployment/switch_traffic.sh` in a
# SECOND terminal while this is still going. It hits the stable endpoint
# (nginx, :8080) continuously and tallies every HTTP status code it saw.
# If the switch is truly zero-downtime, every single request should come
# back 200 — no 502s, no connection-refused, no drops.
#
# Usage: bash deployment/verify_zero_downtime.sh [duration_seconds]
set -euo pipefail

DURATION="${1:-30}"
END=$((SECONDS + DURATION))
echo "Hitting http://localhost:8080/health for ${DURATION}s..."
echo "(run deployment/switch_traffic.sh in another terminal now)"
echo

while [ $SECONDS -lt $END ]; do
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 2 http://localhost:8080/health || echo "FAILED")
  echo "$code"
  sleep 0.1
done | sort | uniq -c | sort -rn

echo
echo "Any status other than '200' above indicates a dropped or failed request."