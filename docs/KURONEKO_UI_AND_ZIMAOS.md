# KuroNeko Privacy Ops — Web UI & ZimaOS Deployment

This fork (`NightBreedLabs/f-ck_data_brokers`) adds **KuroNeko Privacy Ops**, a zero-dependency Web UI, launcher, and Docker/ZimaOS deployment on top of `f*ck_data_brokers`.

---

## 1. Files Added

- `fdb_ui.py` — Zero-dependency Python HTTP server (`http.server.ThreadingHTTPServer`) and CLI runner.
- `launch-ui.sh` — Executable Bash launcher for Bazzite KDE + Niri.
- `ui/index.html` — Single-page Web UI with a midnight-obsidian / ice-cyan / mint-teal / amber-gold theme (no pink).
- `ui/kuroneko-mascot.jpg` — Custom anime game key-art catgirl mascot illustration.
- `Dockerfile` & `.dockerignore` — Lightweight `python:3.12-slim` container image.
- `docker-compose.zimaos.yml` — ZimaOS / CasaOS-compatible Compose manifest (`x-casaos` metadata).

---

## 2. Web UI Features (`fdb_ui.py` & `ui/index.html`)

All 27 CLI subcommands and their flags/options are exposed via checkboxes, dropdowns, and inputs:

- **Ops Deck & Setup**:
  - `setup` — Non-interactive profile editor (`name`, `email`, `email2`, `alias_domain`, `country`, `city`, `region`, `place` jurisdiction dropdown, `reply_only` checkbox).
  - **Saved Mail & SMTP Config (`mail.json`)** — Persists `smtp_pass`, `smtp_host`, `smtp_port`, `imap_host`, and `imap_user` in `$FDB_HOME/mail.json` (`0600`). Automatically injected into `send`, `inbox`, `auto`, `Auto-Schedule`, and `/mcp` without echoing the password back over HTTP.
  - `business` — Checkbox toggle for B2B work-contact brokers (`on` / `off`).
  - `brokers`, `status`, `more`, `update`.
- **Letters & Forms**:
  - `letters` (`--limit`, `--match`, `--everything` checkbox).
  - `forms` (`--limit`, `--match`).
  - `send` (`--limit` + in-memory-only `FDB_SMTP_PASS`, `FDB_SMTP_HOST`, `FDB_SMTP_PORT`).
  - `sent` (`refs` input or `all` checkbox).
  - `checkform` (`ref`, optional `url`) and `noid` (`ref`).
- **Tracker & Replies**:
  - `list` (`text`, `--page`, `--hide` checkbox, `--theirs`).
  - `find`, `apps`, `add`, `skip` (`--undo` checkbox).
  - `inbox` (in-memory `FDB_SMTP_PASS` / `FDB_IMAP_HOST`), `reply` (paste reply text), `chase`, `teach` (`kind` dropdown + `phrase`), `share`.
- **Auto, Personas & Security**:
  - `auto` (`--limit`, `--send` checkbox, `--inbox` checkbox).
  - **Auto-Schedule (24/7 Autopilot)**: Persistent background scheduler stored in `$FDB_HOME/schedule.json` (`0600`). Supports `hours`, `days`, and `weeks` intervals, SMTP-safe cadence presets (`Weekly Conservative`, `Every 3 Days Steady`, `Daily Low-Volume`, `Every 12 Hours Light`), a live emails/day rate indicator, and a minimum 4-hour guardrail when `--send` is enabled.
  - `persona` (`action` dropdown, selectable persona dropdown, `--minutes`, `--show` checkbox).
  - `password` (masked leak check) and `mcp` (stdio server command info).

---

## 3. Running Locally (Workstation)

```bash
cd ~/nightbreedlabs/f-ck_data_brokers
./launch-ui.sh
# Or with options:
python3 fdb_ui.py --host 127.0.0.1 --port 8742 --no-browser
```

State is stored in `~/.fuck_data_brokers/` (or `$FDB_HOME` if set).

---

## 4. ZimaOS Docker Deployment

- **Image**: `kuroneko-privacy-ops:latest` (built from `Dockerfile` on ZimaOS with `DOCKER_CONFIG=/tmp/.docker`).
- **Compose Path (ZimaOS Dashboard / CasaOS)**: `/var/lib/casaos/apps/kuroneko-privacy-ops/docker-compose.yml`
- **Persistent Data Volume**: `/DATA/AppData/kuroneko-privacy-ops` -> `/data` (`FDB_HOME=/data`)
- **Web UI URL (LAN)**: `http://192.168.8.180:8742/`
- **ZimaOS Dashboard URL**: `http://192.168.8.180:85/` (or `https://192.168.8.180:445/`)
- **Healthcheck**: `GET http://127.0.0.1:8742/api/meta` every 30s.

### Updating the ZimaOS Container

```bash
export DOCKER_CONFIG=/tmp/.docker
rm -rf /tmp/kuroneko-build
git clone --depth 1 https://github.com/NightBreedLabs/f-ck_data_brokers.git /tmp/kuroneko-build
docker build -t kuroneko-privacy-ops:latest /tmp/kuroneko-build
rm -rf /tmp/kuroneko-build
docker compose -f /var/lib/casaos/apps/kuroneko-privacy-ops/docker-compose.yml up -d --force-recreate
```

---

## 5. MCP Integration (ZimaOS 24/7 Container)

`fdb_ui.py` exposes `POST /mcp` (JSON-RPC 2.0 delegated to `fuck_data_brokers.mcp_server.mcp_line`), allowing AI clients on the workstation to share the exact same `/DATA/AppData/kuroneko-privacy-ops` state as the ZimaOS Web UI.

- **Bridge Script**: `fdb_mcp_bridge.py` forwards stdio JSON-RPC to `http://192.168.8.180:8742/mcp` (override via `FDB_MCP_URL`), bypassing local HTTP proxies.
- **Antigravity**: Configured in `~/.gemini/config/mcp_config.json` under `mcpServers.kuroneko-privacy-ops`.
- **Codex (App & CLI)**: Configured in `~/.codex/config.toml` under `[mcp_servers.kuroneko-privacy-ops]`.

---

## 6. GitHub & Gitea Sync

- **Canonical Source**: `https://github.com/NightBreedLabs/f-ck_data_brokers` (`origin`)
- **ZimaOS Gitea Pull Mirror**: `gitea:NightBreedLabs/f-ck_data_brokers.git` (`gitea`, 8h mirror interval)
