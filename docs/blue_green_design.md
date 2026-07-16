# Blue-Green Deployment Design

No Kubernetes — this demonstrates the blue-green concept using nginx as a thin
routing layer in front of two identical API containers, driven by
`deployment/docker-compose.blue-green.yml` and `deployment/switch_traffic.sh`.

## 1. Strategy

Two containers, `api-blue` (host port `8001`) and `api-green` (host port
`8002`), both built from the same image as the main API — same Dockerfile, same
code. The only thing that distinguishes them is which one is currently
receiving live traffic. `nginx` sits in front of both, exposed on `:8080`,
and is the single stable endpoint clients ever talk to; they never call `8001`
or `8002` directly.

`deployment/nginx/nginx.conf` defines an `upstream` block with exactly one of
the two `server` lines active at a time:
```nginx
upstream fraud_backend {
    server api-blue:8000;      # ACTIVE
    # server api-green:8000;   # STANDBY
}
```
On startup, blue is active and green is idle-but-running — fully booted,
passing its own healthcheck, just not receiving any requests. To roll out a
new version in a real deployment (not this demo, where both are literally
identical), you'd rebuild only the standby container with the new code,
verify it's healthy on its direct port, and only then cut traffic over — the
previous version stays running the entire time as an instant rollback target.

## 2. Cutover

`switch_traffic.sh` does three things, in order:
1. Detects which of blue/green is currently active by grep-ing the
   uncommented `server` line in `nginx.conf`.
2. Uses `sed` to comment out the active line and uncomment the standby line —
   a plain text edit, nothing running is touched yet.
3. Runs `docker compose exec -T nginx nginx -s reload`.

**Why the reload is zero-downtime:** `nginx -s reload` is a *graceful*
config reload. Nginx starts new worker processes using the updated `upstream`
config while the old workers are allowed to finish whatever requests they're
already handling, then exit. The listening socket on `:8080` is never closed
or rebound — new connections arriving during the reload are simply picked up
by the new workers. No request is dropped and no client sees a connection
error, because at no point is anything actually stopped before its
replacement is ready.

## 3. Health gate & rollback

Before flipping anything, `switch_traffic.sh` polls the **target's own direct
port** (`8001` or `8002`, not through nginx) at `/health`, up to 20 times with
a 2s pause between attempts (40s total):
```bash
curl -sf "http://localhost:${target_port}/health"
```
If the target never responds healthy in that window, the script exits with an
error and leaves the currently-active version serving traffic — it will never
cut over to something unverified.

**Rollback is the same script.** Since the script always detects "current"
from the live state of `nginx.conf` rather than tracking a separate "which
one is newer" flag, running `switch_traffic.sh` a second time simply flips
back to whatever was active before. There's no separate rollback path to
maintain or get out of sync.

## 4. How this maps to Kubernetes

The nginx `upstream` block with two commented/uncommented `server` lines is
standing in for what a Kubernetes `Service` selector does: instead of editing
a config file and reloading a proxy, you'd run two `Deployments` (e.g. labeled
`version: blue` and `version: green`) and repoint a single `Service`'s
selector between them — `kubectl patch service fraud-api -p
'{"spec":{"selector":{"version":"green"}}}'`. The mechanism is the same
shape: the switch is a metadata change, not a restart, so existing connections
drain naturally via the Service's endpoint list updating rather than any pod
being killed, and rollback is patching the selector back.

## 5. Evidence

Reproduced live against the running blue-green stack. While continuously
polling the stable endpoint (`deployment/verify_zero_downtime.sh`, hitting
`http://localhost:8080/health` every 100ms for 30s) in one terminal,
`switch_traffic.sh` was run in a second terminal to cut traffic over.

```
Hitting http://localhost:8080/health for 30s...
(run deployment/switch_traffic.sh in another terminal now)
 223 200

Any status other than '200' above indicates a dropped or failed request.
```

**223 requests fired during the switch window. All 223 returned `200`.
Zero drops, zero non-200 responses, zero connection failures.** This is the
concrete evidence that `nginx -s reload`'s graceful worker-drain behavior
(Section 2) actually holds in practice, not just in theory: clients hitting
the stable `:8080` endpoint never saw so much as a single failed request
while the backend was cut over from one version to the other underneath
them.

One infra bug found and fixed along the way, also worth noting for the
report: the original `deployment/docker-compose.blue-green.yml` bind-mounted
`nginx.conf` as a **single file** (`./nginx/nginx.conf:/etc/nginx/nginx.conf:ro`).
`sed -i` on macOS rewrites files via temp-file-then-rename rather than
editing in place, which is known to leave Docker Desktop for Mac's
single-file bind mounts pointing at a stale inode after the first edit — the
very first switch worked, but a second switch on the same running containers
failed with `nginx: [emerg] open() "/etc/nginx/nginx.conf" failed (2: No such
file or directory)`, even though the file plainly still existed on the host.
Fixed by bind-mounting the containing directory instead
(`./nginx:/etc/nginx:ro`), which doesn't have this failure mode — directory
mounts track the folder as a whole rather than one specific file's inode.