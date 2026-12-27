# Configuration Reference

TreeHoster separates **runtime secrets** (`.env`) from **declarative site & data configuration** (`config.yaml` / `deployment.yaml`, or `.toml`).

- **Local development** works out of the box with **no `.env` file** (safe defaults, SQLite, `DEBUG=1`).
- **Production** requires `.env` with `PRODUCTION=1` and a strong `DJANGO_SECRET_KEY`.
- **Both YAML and TOML** are supported (`config.yaml`/`.yml`/`.toml` and `deployment.yaml`/`.yml`/`.toml`). Use one format per file — having two config files in the same directory raises a validation error.

## Recommended Data Repository Layout

Keep 100% of your personal data outside the `treehoster` checkout and point `TREEHOSTER_DATA_DIR` at it:

```text
my_family_data/
├── config.yaml                 # Optional shared rules across all deployments
├── family.ged                  # Master GEDCOM file(s)
├── place_coords.json           # Persisted geocoding cache (offline builds)
├── citations/
│   └── my-tree/                # Per-tree slug (or legacy flat citations/{xml,jpg})
│       ├── xml/                # Archival transcription XMLs
│       └── jpg/                # Archival scan images
├── fixtures/
│   ├── site.json               # Optional site/user fixture overrides
│   └── user.json
└── deployments/
    ├── private_archive/
    │   └── deployment.yaml     # Login-gated full tree
    └── public_branch/
        ├── deployment.yaml     # Public pruned showcase
        └── pages/
            ├── home/
            │   ├── body.html
            │   └── images/
            └── origin-story/
                ├── body.html
                ├── preview.html
                └── images/
```

Validate any data repository before building:

```bash
python manage.py validate_config
# or explicitly:
python manage.py validate_config --data-dir /path/to/my_family_data
```

---

## Shared Data Config (`<data_dir>/config.yaml` or `config.toml`)

All keys are optional. Convention defaults (`citations/`, `fixtures/`, `place_coords.json`) are detected automatically when present.

```yaml
citations_dir: citations          # Relative to data_dir or absolute
fixtures_dir: fixtures
place_cache: place_coords.json

# Regex replacements applied to raw GEDCOM text before parsing
gedcom_replacements:
  - pattern: 'Old Spelling, Province'
    replace: 'Canonical Place, County, Province'

# Case-insensitive location markers -> canonical country (for lob::* tags)
geo_region_rules:
  Germany: [heidelberg, baden]
  France: [strasbourg, colmar, alsace]

# Surname -> 3-letter country code overrides (for sur::* tags)
surname_origin_overrides:
  Aldridge: eng
  Vogel: ger

# Optional manual coordinate overrides
place_overrides:
  "My Village, Region, Country":
    lat: 49.3988
    lng: 8.6724

# Shared tree viewer/editor grants (applied when deployment sets options.grant_viewers: true)
shares:
  - username: family_viewer
    role: viewer                  # viewer | editor
    can_view_private: true

# Default SSH/VPS settings inherited by every deployment's `server:` block
server_defaults:
  host: 203.0.113.10
  user: deploy
  remote_group: www-data
  ssh_port: 22
```

---

## Deployment Config (`deployments/<slug>/deployment.yaml` or `.toml`)

Scaffold a starter deployment with:

```bash
python manage.py init_deployment mysite \
  --domain mysite.example.com \
  --title "My Family Archive" \
  --format yaml   # yaml (default) | toml | py
```

### Complete Annotated Example (YAML)

```yaml
slug: mysite                      # Optional; defaults to folder name
domain: mysite.example.com        # Required
title: My Family Archive          # Required
subtitle: Ancestry & Historical Records
copyright: "© My Family Archive"

contact:
  name: Jane Researcher
  bio: Preserving family history and primary records.
  email: jane@example.com

require_login: false              # true = Private Deployment Mode (gates all views + /media/)
enable_login: false               # false = disables /login/ and /logout/ on public showcases
default_basemap: archival         # archival | historical_atlas | osm | topo | offline
home_page: home                   # Page slug to render at / (or null for default landing)
primary_tree: My Family Tree      # Default tree for single-tree navigation
include_citations: true
include_user_fixtures: true

trees:
  - gedcom: family.ged            # Relative to data_dir (use ./ for deployment-relative)
    owner: admin
    name: My Family Tree          # Optional display name override
    slug: my-family               # URL slug: /tree/my-family/...
    citations: my-family          # Folder under citations_dir (defaults to tree slug)
    visibility: public            # public | private | unlisted
    root_person:                  # String ("Jane Doe 1870" / "@I123@") OR dict
      given_name: Jane
      family_name: Doe
      birth_year: 1870
    me_person: null               # null = first GEDCOM individual; "" or false = none; or person spec
    root_scope: upstream          # all | upstream | downstream
    prune_to_root: true           # Physically delete people outside root_scope at build time
    # Optional per-tree overrides:
    # import_citations: true      # true | false | only_matched
    # citations_xml_dir: citations/custom/xml
    # citations_img_dir: citations/custom/jpg
    # shares: [{username: editor1, role: editor, can_view_private: true}]

pages:
  - slug: home
    title: Welcome to My Family Archive
    short_title: Home
    # dir defaults to pages/<slug> automatically if that folder exists
    visibility: public
    sort_order: 10
  - slug: origin-story
    title: Origin Story
    short_title: Origin Story
    summary: Optional summary shown on /pages/.
    pub_date: "2024-06-01"
    visibility: public            # public | private | unlisted
    show_in_footer: true
    sort_order: 20

menu:
  - label: Tree
    preset: tree                  # Expands Info, People, Tags, Places, Citations, Sources
    sort_order: 5
  - label: Visualizations
    preset: visualizations        # Expands all 12 built-in visualization views
    sort_order: 10
  - label: Stories
    sort_order: 50
    children:
      - label: Origin Story
        page: origin-story
      - label: All Stories
        type: page_index
  - label: Contact
    type: contact
    sort_order: 60

server:                           # Optional; inherits from config.yaml server_defaults
  project_dir: /var/www/mysite.example.com
  gunicorn_service: gunicorn-mysite
  # Optional overrides: host, user, remote_group, ssh_port, ssh_key, gunicorn_socket,
  # ssl_cert_path, ssl_key_path, www_alias, extra_rsync_args

options:
  grant_viewers: false
```

### TOML Equivalent Notes

In `.toml`, use standard TOML table syntax (`[contact]`, `[server]`, `[[trees]]`, `[[pages]]`, `[[menu]]`, `[[menu.children]]`). Run `python manage.py init_deployment mysite --domain ... --title ... --format toml` to generate a ready-to-edit TOML template.

---

## Environment Variables (`.env`)

Copy `.env.example` to `.env` when configuring a data repository or deploying to production:

| Variable | Default | Purpose |
|---|---|---|
| `TREEHOSTER_DATA_DIR` | `""` | Path to your private data repository |
| `TREEHOSTER_DEPLOYMENT` | `""` | Active deployment slug (usually set automatically by `build_deployment` / `preview_deployment`) |
| `PRODUCTION` | `0` | Enables HTTPS/HSTS, secure cookies, `CSRF_TRUSTED_ORIGINS`, and requires a real `DJANGO_SECRET_KEY` |
| `ON_SERVER` | `0` | Uses `MEDIA_DIR` and Nginx `X-Accel-Redirect` for `/media/` instead of `.deployments/<slug>/` |
| `DJANGO_DEBUG` | `1` (dev) / `0` (prod) | Django debug mode |
| `DJANGO_SECRET_KEY` | dev fallback | Required random secret when `PRODUCTION=1` |
| `DOMAIN_NAME` / `SERVER_IP` | `localhost` / `127.0.0.1` | Populates `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` |
| `EXTRA_ALLOWED_HOSTS` | `""` | Comma-separated extra hostnames when `DJANGO_DEBUG=0` |
| `ENABLE_LOGIN` / `REQUIRE_LOGIN` | `1` / `0` | Toggle auth routes and site-wide login wall |
| `USE_WHITENOISE` | `0` | Serve static files directly from Gunicorn (used in Docker) |
| `MAP_OFFLINE_ONLY` | `0` | Set `1` to disable external map tiles and use built-in offline coastlines |
| `MAP_TILE_HISTORICAL_URL` | `""` | Optional XYZ tile URL template for the Historical Atlas basemap |
| `TREES_USE_POSTGRES` | `0` | Set `1` to use PostgreSQL instead of SQLite |
