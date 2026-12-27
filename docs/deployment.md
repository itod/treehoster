# Deployment & Self-Hosting

TreeHoster supports two primary hosting styles: **single-container Docker** and **multi-site Linux VPS (Nginx + Gunicorn)**.

## Management Commands Cheat Sheet

Every task is a standard Django command (optional short aliases live in `kommando.py`):

| Command | Alias (`kommando.py`) | Purpose |
|---|---|---|
| `python manage.py init_deployment <slug>` | `id` | Scaffold a new `deployment.yaml` (or `.toml`/`.py`) |
| `python manage.py validate_config` | `vc` | Validate `config.*` and all deployments |
| `python manage.py list_deployments` | `ld` | Show deployments, local build status, and remote targets |
| `python manage.py build_deployment <slug \| --all>` | `build` | Build isolated SQLite DB + media under `.deployments/<slug>/` |
| `python manage.py preview_deployment <slug>` | `prev` | Run local `runserver` against a built deployment |
| `python manage.py import_site` | `is` | Fast-refresh Website settings, Pages, Images, and Menu |
| `python manage.py render_deploy_configs <slug \| --all>` | `rc` | Generate Nginx vhost, Gunicorn `.socket`/`.service`, and `.env.production` |
| `python manage.py push_deployment <slug>` | `push` | Push built DB + DB-referenced media via rsync/SSH and restart Gunicorn |
| `python manage.py geocode_places` | `gp` | Populate `place_coords.json` for unmapped places |
| `python manage.py clear_cache` | `ccd` | Clear configured Django caches |
| `python manage.py test trees` | `te` | Run the test suite |

---

## Option 1: Docker Self-Hosting

### Run the Built-In Demo

```bash
docker compose up --build
```

### Host Your Own Data Repository

1. Mount your data directory into the container in `docker-compose.yml`:
   ```yaml
   volumes:
     - treehoster_builds:/app/.deployments
     - ./my_family_data:/data:ro
   ```
2. Update the environment variables in `docker-compose.yml`:
   ```yaml
   environment:
     TREEHOSTER_DATA_DIR: /data
     TREEHOSTER_DEPLOYMENT: mysite
     PRODUCTION: "1"
     DOMAIN_NAME: family.example.com
     DJANGO_SECRET_KEY: "<generate-a-50-char-random-key>"
   ```
3. On first boot (`TREEHOSTER_AUTO_BUILD=1`), `deploy/docker_entrypoint.py` automatically builds the deployment into the persistent volume before launching Gunicorn with WhiteNoise static serving and Django-gated `/media/`.

To force a rebuild after updating your GEDCOM or stories:

```bash
docker compose exec treehoster python manage.py build_deployment mysite --data-dir /data
docker compose restart treehoster
```

---

## Option 2: Multi-Site Linux VPS (Nginx + Gunicorn)

TreeHoster's recommended VPS workflow builds each site locally in isolation under `.deployments/<slug>/` and pushes only the built SQLite DB and DB-referenced media files over SSH/rsync.

### 1. Generate Server Configs

```bash
python manage.py render_deploy_configs mysite
# Writes to <data_dir>/deployments/mysite/generated/:
#   - mysite.example.com.conf       (Nginx vhost; uses /_protected_media/ when require_login: true)
#   - gunicorn-mysite.socket
#   - gunicorn-mysite.service
#   - .env.production               (preserved on reruns unless --force is passed)
```

### 2. First-Time Server Provisioning

On your server (e.g. `/var/www/mysite.example.com`):

1. Clone `treehoster` into `/var/www/mysite.example.com/treehoster` and create a venv in `/var/www/mysite.example.com/venv`:
   ```bash
   python3 -m venv /var/www/mysite.example.com/venv
   /var/www/mysite.example.com/venv/bin/pip install -r /var/www/mysite.example.com/treehoster/requirements.txt
   ```
2. Copy the rendered `.env.production` to `/var/www/mysite.example.com/treehoster/.env`.
3. Install the Gunicorn systemd units into `/etc/systemd/system/`:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now gunicorn-mysite.socket gunicorn-mysite.service
   ```
4. Install the rendered Nginx `.conf` into `/etc/nginx/sites-available/`, symlink into `sites-enabled/`, provision TLS (`certbot --nginx`), and reload Nginx (`sudo nginx -t && sudo systemctl reload nginx`).

### 3. Build, Preview & Push

```bash
python manage.py build_deployment mysite
python manage.py preview_deployment mysite --port 8000

# Dry-run first to inspect every rsync & SSH command
python manage.py push_deployment mysite --dry-run

# Push DB + DB-referenced media, collectstatic, clear_cache, and restart Gunicorn
python manage.py push_deployment mysite
```

Granular push flags: `--db-only`, `--media-only`, `--restart-only`.

### Private Media Protection (`X-Accel-Redirect`)

When `require_login: true`, `render_deploy_configs` automatically omits public `location /media/` and configures an `internal` `location /_protected_media/` block so Nginx only serves scan/page images after Django verifies the user's session.

---

## Optional PostgreSQL

SQLite is the default and handles thousands of people and citations with FTS5 full-text search out of the box. To use PostgreSQL instead:

1. Install the driver: `pip install psycopg`
2. Create the database and role:
   ```sql
   CREATE ROLE treehoster LOGIN PASSWORD 'strong-password';
   CREATE DATABASE trees OWNER treehoster;
   ```
3. Set `TREES_USE_POSTGRES=1` and the `TREES_DB_*` variables in `.env`.
