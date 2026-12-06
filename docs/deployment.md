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

- **Daily deployment** — every green `daily` build deploys to
  `https://petrichor.linard.fr` through CI over SSH (RB-08, issue #8); no
  staging, no `main` deployment. The VPS reverse proxy routes the hostname to
  the container's loopback port 8080. Deployment is identified by the commit
  SHA it was built from (engineering-rules N3).

The shared platform decisions are tracked in `saucisson-pn/infrastructure`
(the platform registry of ADR-0010 is still pending; owner decision
2026-12-06, issue #19 comment); this instance adapts at the boundary only.
