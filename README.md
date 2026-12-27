# TreeHoster

TreeHoster is an open-source Django web application for hosting, researching, citing, and publishing family trees — as private multi-tree research archives, public family-line showcases, or both from a single codebase.

## Highlights

- **Interactive Visualizations (9 Views)**: Radial Fan Chart (with PNG export and `TagGroup` coloring), Hourglass Chart, Descendant Tree, Lifespan Timeline, Pedigree Completeness, Origin Flow (Sankey), Archival Evidence Heatmap, Village Migration Network, and a self-hosted Leaflet Ancestor Map + per-person Life-Path Maps (with historical tile/border overlays and an offline vector fallback).
- **Archival Citations & Scan Lightbox**: Import multi-language HTML/XML transcriptions and document scans, displayed inline on events and inspectable in a zoom/pan/rotate/contrast lightbox with a side-by-side transcription drawer.
- **Research & Discovery Tools**: SQLite FTS5 full-text search (with keyboard quick-search), arbitrary two-person Relationship Finder, Ahnentafel & descendant tables, Places index, and a Research Audit & Consistency Checker.
- **Story Pages & Custom Menus**: Folder-per-page HTML bundles (`body.html`, `preview.html`, `images/`) with privacy-aware `[[...]]` shortcodes and declarative navigation menus.
- **Privacy & Subtree Pruning**: Lock an entire site behind login (`require_login: true`, including `/media/` via Nginx `X-Accel-Redirect`), or prune a public showcase down to one ancestor's upstream/downstream line at build time with zero living people in the database.
- **Declarative YAML/TOML Configuration**: Manage one or many sites cleanly in `config.yaml` and `deployment.yaml` (or `.toml`) with zero Python boilerplate, keeping 100% of your personal data in a separate private repository.
- **Self-Hosted & Hardened**: Zero external JS/CSS CDNs, Light / Sepia / Dark archival themes + `@media print`, enforced Content Security Policy (`django-csp`), and production HTTPS/SEO defaults.

## Try the Built-In Demo (60 Seconds)

TreeHoster ships with a fictional multi-generation demo tree (`examples/demo_data/`) and runs locally **without** a `.env` file.

### Local Python

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

python manage.py build_deployment demo --data-dir examples/demo_data
python manage.py preview_deployment demo --data-dir examples/demo_data
```

Open **http://127.0.0.1:8000/** to browse the fictional **Aldridge–Vogel Archive** (29 people, 9 geocoded places, sample bilingual parish records, story pages, and all 9 visualizations).

### Docker

```bash
docker compose up --build
```

Open **http://localhost:8000/**. See [docs/deployment.md](docs/deployment.md) to mount your own data repository.

## Import Your Own GEDCOM

### Option A — Quick Single-Tree Import

```bash
python manage.py rebuild_db
python manage.py changepassword admin
python manage.py import_tree --gedcom /path/to/family.ged --owner admin
python manage.py runserver
```

### Option B — Declarative Data Repository (Recommended)

Keep all personal GEDCOMs, citations, story pages, and site configs in a separate private folder or git repo:

```bash
cp .env.example .env
# Set TREEHOSTER_DATA_DIR="/path/to/my_family_data" in .env

python manage.py init_deployment mysite \
  --domain family.example.com \
  --title "My Family Archive"

python manage.py validate_config
python manage.py build_deployment mysite
python manage.py preview_deployment mysite
```

## Documentation

- [Configuration Reference](docs/configuration.md) — `.env` runtime settings + YAML/TOML `config.yaml` and `deployment.yaml` schema.
- [Pages, Shortcodes & Menus](docs/pages-and-shortcodes.md) — Folder-per-page bundles, `[[...]]` shortcodes, and navigation menus.
- [GEDCOM, Pruning, Citations & Geocoding](docs/gedcom-and-citations.md) — Subtree scoping, `lob::`/`sur::` tags, XML citation archives, and offline place coordinates.
- [Deployment & Self-Hosting](docs/deployment.md) — Multi-site build/push workflow, Linux Nginx + Gunicorn + `X-Accel-Redirect`, Docker, and PostgreSQL.
- [Python Plugins (Advanced)](docs/plugins.md) — Optional `ImportPlugin` / `deployment.py` escape hatch for custom hooks or cloud storage backends.

## Development & Tests

```bash
python manage.py test trees
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) for guidelines.

## License

MIT — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
