# Changelog

## 1.1.0 (unreleased)

The first release since 1.0. It adds health tracking across fleets, baselines, fleet-wide MispQL queries, built-in usage monitoring, jobs, and a new Strategic View, and closes several security gaps.

### ⚠️ Before you upgrade

- **Back up the database first.** The upgrade migrates it, and there is no supported way back to 1.0.
- **Back up the encryption key** after the first start: `backend/database/encryption_key`, or `./run/encryption_key` with Docker. MISP authkeys are now encrypted in the database and can't be read without it. The application refuses to start if the key is missing or doesn't match. See [Encryption key](README.md#-encryption-key).
- **Old database copies still hold keys in clear.** The upgrade encrypts the MISP authkeys and hashes users' API keys, but backups and copies taken before it are unchanged: delete them or guard them as carefully as the keys.
- **With Docker, everyone logs in again**: the session signing secret was a fixed `secret`, it is now generated on the first start and kept (`./run/secret_key`, or `backend/database/secret_key` on a manual install). Accounts still using the documented default password must change it at their next login.
- **Behind a reverse proxy, set `TRUSTED_PROXIES`** (usually `1`). Without it, failed logins are counted against the proxy's address. See [Behind a reverse proxy](README.md#-behind-a-reverse-proxy).
- **InfluxDB and Grafana are no longer used.** Usage metrics are stored in Fleet Commander's own database. Their containers and the `INFLUXDB_*` / `GRAFANA_*` variables can be removed. Old data isn't imported. A Prometheus endpoint is available for existing dashboards.
- **Pin lists are removed**, along with their data.
- **The enrollment bookmarklet is removed**: the browser extension enrolls servers.
- **MispQL is a git submodule**: `git submodule update --init` (`update.sh` does it).
- The web UI builds with **Node.js 24**.

Manual installs update with `bash update.sh`, then restart the web server and the workers. With Docker: `git pull && git submodule update --init && docker compose up -d --build` (migrations run on start).

### ✨ New

- **Strategic View, rebuilt as the fleet's data-flow map.** It replaces the old card view and scales to fleets of 100+ servers.
  - Lenses:
    - *Flow*: where an event would go and where it stops, or where a real event actually is, checked on every server you manage.
    - *Boundary*: what leaves the servers you manage.
    - *Organisations*: where the servers disagree on an organisation.
  - Sync links are coloured by health. The layout is saved.
  - Set up sync between two managed servers by drawing a link, after a check of what it would carry. Remove a link after seeing what it would stop.
- **Needs attention**: health issues across every fleet.
  - Issues cover:
    - sync links classified as ok, degraded, broken or unknown, with what a broken link cuts off;
    - drift from the fleet's baseline;
    - organisations whose UUID or name differs across a fleet;
    - sharing groups that can't reach a server they list;
    - pending account requests;
    - slow servers, with the threshold as a setting;
    - saved queries that answer otherwise.
  - Acknowledge issues alone or in bulk, recheck one on demand, and open the server, the remote administration tab or the map from an issue.
  - Health also shows as a column in the fleet table, as counts per fleet and on Home, and in the notification bell.
- **Baselines.**
  - Rules cover settings, taxonomies, galaxies, object templates, organisations, sharing groups, custom galaxies and the MISP version, and can be taken from a reference server.
  - A drift matrix shows how each server compares.
  - Drift is fixed as a job, after a preview.
  - Saved baselines and presets (including "Focused instance") can be copied into a fleet, and there is a Baselines page.
- **MispQL queries** across many servers.
  - The editor completes statements, and answers show side by side.
  - Saved queries run on a schedule, raise issues when a server answers otherwise, keep their history, and can be followed on the fleet's Usage tab.
- **Usage monitoring built in.**
  - Each server's metric history is kept in Fleet Commander's own database.
  - Usage tabs for a server and for a fleet, which shows totals over time, servers side by side, or one server alone.
  - API requests are split by who made them (users, sync, unknown keys), and Fleet Commander's own traffic is left out.
  - Retention periods are settings. Collection is on by default.
  - A Prometheus endpoint is available. When MISP is slow to search its log, logins are read every 15 minutes, with a hint on how to fix it.
- **Jobs.**
  - Batch plugin actions, baseline fixes, queries, event lookups and sync link setup run as jobs, with live progress, cancel, retry, a timeout on every MISP request, and redaction of secrets.
  - There is a Jobs page, plus Jobs tabs on the fleet and server pages.
- **Organisations and sharing groups** in Remote administration: how each one stands across the fleet, what needs attention, and list / compare / add / edit / copy.
- **Adding users** on a MISP server, with organisation, role and notification options.
- **Scheduler**: every server's data stays fresh without the UI being open. Each full refresh also keeps the server's sync configuration.
- **Toggle plugins** list their choices from the servers they act on.
- **Settings**: the settings modal is rebuilt around one save bar. A new App panel shows the application's health and offers database maintenance.
- **Fleet table**: servers can be pinned to the top, and pages hold 50 servers.
- **Connections**: link health, versions and last test.
- Large JSON answers are gzip-compressed.

### 🔒 Security

- MISP authkeys are encrypted in the database and never sent to clients. Users' API keys are hashed.
- New administrator role. Users, settings and data are scoped per user.
- socket.io connections are authenticated, and users receive only their own events.
- The default password must be changed. Passwords set by an administrator need 12 characters and must be changed at the next login.
- Failed logins are counted per client and account, with `TRUSTED_PROXIES` for setups behind a proxy.
- Images are authenticated and cross-origin access is restricted (`CORS_ALLOWED_ORIGINS`).
- The Grafana and InfluxDB secrets that had been committed to the repository are removed.

### 🐛 Fixes

- Docker Compose works out of the box. The UI calls the API on its own origin instead of `localhost`.
- Plugins (LiveMode, ToggleObject, ModifySyncConnection and the toggle plugins) report failed and refused requests instead of crashing or counting them as done, and no longer change what they weren't asked to.
- Batch actions report per-server and plugin-level failures.
- Logins over time and the instance picture work with MISP 3. Log timestamps are compared in UTC.
- A server that doesn't answer no longer holds a worker for minutes during a refresh.
- Servers with more than 60 sharing groups list them all.
- Thousands of health issues no longer slow the UI down, and fleet health is computed twice as fast.
- Many smaller UI fixes: connections table actions on sorted or paginated rows, links into other fleets' servers, chart range switching, the expired-session login flow, and more.
- Compatibility with marshmallow 4.

## 1.0 (2025-04-08)

First public release.
