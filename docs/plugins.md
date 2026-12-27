# Python Plugins (Advanced Escape Hatch)

Most users will never need to write Python — declarative `config.yaml` / `deployment.yaml` (or `.toml`) covers GEDCOM imports, pruning, regex replacements, geo/surname rules, citations, shares, pages, menus, and rsync deployment.

When you need custom programmatic logic (for example, pushing media to S3/Cloudflare R2, generating custom `TagGroup`s, or dynamically constructing deployments), TreeHoster supports optional Python extensions alongside or instead of YAML/TOML.

## `ImportPlugin` (`<data_dir>/importer.py`)

Drop an `importer.py` subclassing `trees.importers.base.ImportPlugin` into `TREEHOSTER_DATA_DIR` (or point `TREEHOSTER_IMPORTER` / `--plugin` at any `.py` file or dotted module path). Override only the hooks you need:

```python
from pathlib import Path
from trees.importers.base import ImportContext, ImportPlugin, MediaDeployConfig
from trees.importers.media import MediaDeployReport

class CustomStoragePlugin(ImportPlugin):
    def deploy_media(
        self,
        media_root: Path,
        config: MediaDeployConfig,
        relative_paths: list[str] | None,
        context: ImportContext,
    ) -> MediaDeployReport | None:
        # Upload DB-referenced media to S3 / R2 / Backblaze B2 and return a MediaDeployReport,
        # or return None to fall through to the built-in rsync backend.
        return None

    def post_import_tree(self, tree, people: dict, job, context: ImportContext) -> None:
        # Run custom post-processing after GEDCOM import, tags, and places sync.
        pass
```

Available hooks on `ImportPlugin` (see `trees/importers/base.py`):
- `get_fixture_paths(context)`
- `get_import_jobs(context)` / `get_deployments(context)`
- `preprocess_gedcom_text(text, job, context)`
- `get_geo_region_rules(job, context)` / `get_surname_origin_overrides(job, context)`
- `get_place_cache_path(context)` / `get_place_overrides(context)`
- `post_import_tree(tree, people, job, context)` / `post_import_all(trees, context)`
- `get_media_sources(context)` / `get_media_deploy_config(context)` / `deploy_media(...)` / `post_deploy_media(report, context)`
- `get_site_config(context)` / `get_pages(context)` / `get_page_images(context)` / `get_menu_items(context)`

## Python Deployment Specs (`deployment.py`)

You can also scaffold a Python deployment file directly if you prefer code over YAML/TOML:

```bash
python manage.py init_deployment mysite \
  --domain mysite.example.com \
  --title "My Site" \
  --format py
```

Note: keep only one config file (`deployment.yaml`, `deployment.toml`, or `deployment.py`) per deployment folder so discovery is never ambiguous.
