# Deployment (RB-06 local, RB-08 daily)

Two channels, both instance-level:

- **Local development** — `docker compose up --build` brings up PostgreSQL
  16 and the API (multi-stage `Dockerfile.api`: node build of `web/`, then
  `python:3.15-slim` running `petrichor.main`). The API publishes on loopback
  `127.0.0.1:8080` only: `http://127.0.0.1:8080/v1/health` answers
  `{"status":"ok"}` and the built frontend is served under `/ui/` with no URL
  gap. The store defaults to in-memory; set `DATABASE_URL` to use the compose
  PostgreSQL. Verify end to end with:

  ```console
  docker compose up --build --wait
  curl --fail http://127.0.0.1:8080/v1/health
  curl --fail http://127.0.0.1:8080/ui/ | grep -q '<div id="root">'
  docker compose down
  ```

- **Daily deployment** — every push to `daily` runs
  `.github/workflows/deploy.yml`: a canary SSH connection check (the key is
  validated with `ssh-keygen -y` first — a libcrypto rejection of a non-openssh
  secret is the known pitfall), then `deploy/deploy.sh` on the VPS as user
  `deploy`, which checks out the pushed SHA and brings up
  `docker-compose.prod.yml` (API on loopback 8080; PostgreSQL is the shared
  `repo-postgres` on the host, per the issue #7 decision). No staging, no
  `main` deployment; the deployment is identified by the commit SHA
  (engineering-rules N3). The job needs the repository secrets
  `SSH_PRIVATE_KEY` (openssh format) and the variable `VPS_HOST`, set by the
  human; until then the job skips and CI stays green. The VPS-side nginx site
  and stack layout come from `saucisson-pn/infrastructure` (issue opened there
  2026-12-06).

The shared platform decisions are tracked in `saucisson-pn/infrastructure`
(the platform registry of ADR-0010 is still pending; owner decision
2026-12-06, issue #19 comment); this instance adapts at the boundary only.
