"""Extensible pure-Python importer plugin contract and dynamic loader for TreeHoster.

Users can keep private family tree data, custom GEDCOM normalizers, surname/geo
overrides, viewer grants, and additional bulk importers (such as XML citation
archives) in a completely separate repository on disk, and wire it into
TreeHoster via `TREEHOSTER_DATA_DIR` or `TREEHOSTER_IMPORTER` in `.env` (or
CLI `--data-dir` / `--plugin` flags on `manage.py import_tree` and `rebuild_db`).
"""

from dataclasses import dataclass, field
import datetime
import importlib
import importlib.util
import inspect
from pathlib import Path
import sys
from typing import Any

from django.conf import settings


DEFAULT_FIXTURE_NAMES = ('site', 'group', 'user')

DEFAULT_MEDIA_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.pdf', '.mp4', '.m4v', '.webm')


@dataclass
class MediaSource:
    """Declares a local directory of media files to collect into MEDIA_ROOT/<media_subdir>."""

    source_dir: Path
    media_subdir: str = 'citations'
    extensions: tuple[str, ...] = DEFAULT_MEDIA_EXTENSIONS
    recursive: bool = False

    def __post_init__(self):
        self.source_dir = Path(self.source_dir).expanduser()
        self.media_subdir = self.media_subdir.strip().strip('/')
        self.extensions = tuple(ext.lower() for ext in self.extensions)


@dataclass
class MediaDeployConfig:
    """Target configuration for deploying MEDIA_ROOT to a remote server or custom storage backend."""

    backend: str = 'rsync'
    remote_host: str = ''
    remote_user: str = ''
    remote_media_dir: str = ''
    ssh_port: int = 22
    ssh_key: str = ''
    remote_group: str = ''
    chmod: str = 'Du=rwx,Dg=rwx,Do=rx,Fu=rw,Fg=rw,Fo=r'
    extra_rsync_args: tuple[str, ...] = ()


@dataclass
class GedcomImportJob:
    """Declares a single GEDCOM tree to import."""

    gedcom_path: Path
    owner_username: str
    tree_name: str | None = None
    tree_slug: str | None = None
    citations_slug: str | None = None
    visibility: int | None = None
    root_person_spec: str | dict[str, Any] | None = None
    me_person_spec: str | dict[str, Any] | None = None
    root_scope: str = 'all'
    prune_to_root: bool = False
    options: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        self.gedcom_path = Path(self.gedcom_path).expanduser()
        if self.tree_slug is not None:
            self.tree_slug = self.tree_slug.strip() or None
        if self.citations_slug is not None:
            self.citations_slug = self.citations_slug.strip() or None


@dataclass
class SiteConfigSpec:
    """Declarative Website configuration for a showcase or private deployment."""

    code: str = 'treehoster'
    title: str | None = None
    subtitle: str = ''
    copyright: str = ''
    head_html: str = ''
    primary_tree_name: str | None = None
    home_page_slug: str | None = None
    require_login: bool = False
    default_basemap: str = 'archival'
    contact_name: str = ''
    contact_bio: str = ''
    contact_email: str = ''


@dataclass
class PageSpec:
    """Declarative Home Page or Story Page definition.

    Supports both folder-per-page bundles (`page_dir=PAGES_DIR / '<slug>'` containing
    `body.html`, optional `preview.html`, and optional `images/` or `files/` directories)
    and legacy flat HTML files (`html_path=PAGES_DIR / '<slug>.html'`).
    """

    slug: str
    title: str
    short_title: str = ''
    summary: str = ''
    preview_html: str = ''
    preview_html_path: Path | None = None
    body_html: str = ''
    html_path: Path | None = None
    page_dir: Path | None = None
    tree_name: str | None = None
    visibility: int = 0
    show_in_footer: bool = False
    show_gallery: bool = False
    pub_date: datetime.date | str | None = None
    sort_order: int = 100
    related_person_atids: tuple[str, ...] = ()
    auto_discover_images: bool = True

    def __post_init__(self):
        if self.html_path is not None:
            self.html_path = Path(self.html_path).expanduser()
        if self.preview_html_path is not None:
            self.preview_html_path = Path(self.preview_html_path).expanduser()
        if self.page_dir is not None:
            self.page_dir = Path(self.page_dir).expanduser()
        self.related_person_atids = tuple(self.related_person_atids or ())


@dataclass
class PageImageSpec:
    """Declarative custom image for Home/Story pages (collected under MEDIA_ROOT/pages/)."""

    slug: str
    image_path: Path
    page_slug: str | None = None
    alt_text: str = ''
    caption: str = ''
    sort_order: int = 0

    def __post_init__(self):
        self.image_path = Path(self.image_path).expanduser()


@dataclass
class MenuItemSpec:
    """Declarative navigation menu item (top-level link or 1-level dropdown)."""

    label: str
    target_type: str = 'page'
    page_slug: str | None = None
    tree_name: str | None = None
    custom_url: str = ''
    sort_order: int = 100
    is_visible: bool = True
    open_in_new_tab: bool = False
    children: tuple['MenuItemSpec', ...] = ()

    def __post_init__(self):
        self.children = tuple(self.children or ())


@dataclass
class ImportContext:
    """Shared context passed to every `ImportPlugin` hook."""

    data_dir: Path | None = None
    options: dict[str, Any] = field(default_factory=dict)
    stdout: Any = None
    deployment: Any = None


class ImportPlugin:
    """Base class for user-defined TreeHoster bulk-import extensions.

    Subclasses only need to override the hooks they care about.
    """

    def get_fixture_paths(self, context: ImportContext) -> dict[str, Path]:
        """Return `{logical_name: Path}` overrides for `rebuild_db` fixtures
        (e.g. `'site'`, `'group'`, `'user'`).
        """
        return {}

    def get_import_jobs(self, context: ImportContext) -> list[GedcomImportJob]:
        """Return one or more `GedcomImportJob` objects to bulk-import."""
        return []

    def preprocess_gedcom_text(
        self,
        text: str,
        job: GedcomImportJob,
        context: ImportContext,
    ) -> str:
        """Transform raw GEDCOM text before parsing (e.g. location cleanups)."""
        return text

    def get_geo_region_rules(
        self,
        job: GedcomImportJob,
        context: ImportContext,
    ) -> dict[str, tuple[str, ...]]:
        """Return `{canonical_country: (lowercase_marker, ...)}` for `lob::*` tags."""
        return {}

    def get_surname_origin_overrides(
        self,
        job: GedcomImportJob,
        context: ImportContext,
    ) -> dict[str, str]:
        """Return `{surname: 3_letter_country_code}` overrides for `sur::*` tags."""
        return {}

    def get_place_cache_path(self, context: ImportContext) -> Path | None:
        """Return path to a persisted `place_coords.json` geocoding cache (optional)."""
        return None

    def get_place_overrides(self, context: ImportContext) -> dict[str, dict[str, Any]]:
        """Return `{place_name_or_key: {'lat': float, 'lng': float, ...}}` manual coordinate overrides."""
        return {}

    def post_import_tree(
        self,
        tree,
        people: dict,
        job: GedcomImportJob,
        context: ImportContext,
    ) -> None:
        """Run after a tree is built and base tags are synced (e.g. sharing,
        production privacy filters, citation archive imports, custom TagGroups).
        """
        return None

    def post_import_all(self, trees: list, context: ImportContext) -> None:
        """Run once after all `GedcomImportJob`s in the pipeline complete."""
        return None

    def get_media_sources(self, context: ImportContext) -> list[MediaSource]:
        """Declare local media source directories to collect into `MEDIA_ROOT`."""
        return []

    def get_media_deploy_config(self, context: ImportContext) -> MediaDeployConfig | None:
        """Return remote deployment configuration (host/user/dir/backend) for `deploy_media --remote`."""
        return None

    def deploy_media(
        self,
        media_root: Path,
        config: MediaDeployConfig,
        relative_paths: list[str] | None,
        context: ImportContext,
    ) -> Any | None:
        """Optional custom remote deployment backend (e.g. AWS S3, Cloudflare R2, Backblaze B2).

        Return a `MediaDeployReport` to handle remote deployment directly, or `None` to
        fall through to TreeHoster's built-in backend (`rsync`).
        """
        return None

    def post_deploy_media(self, report: Any, context: ImportContext) -> None:
        """Run after local or remote media deployment completes."""
        return None

    def get_site_config(self, context: ImportContext) -> SiteConfigSpec | None:
        """Return a `SiteConfigSpec` to configure Website title, primary tree, home page, and login mode."""
        return None

    def get_pages(self, context: ImportContext) -> list[PageSpec]:
        """Return `PageSpec` entries to upsert Home and Story pages from pure Python / HTML files."""
        return []

    def get_page_images(self, context: ImportContext) -> list[PageImageSpec]:
        """Return `PageImageSpec` entries to import custom site/page images into MEDIA_ROOT/pages/."""
        return []

    def get_menu_items(self, context: ImportContext) -> list[MenuItemSpec]:
        """Return ordered top-level `MenuItemSpec` entries (with optional nested dropdown children)."""
        return []

    def get_deployments(self, context: ImportContext) -> list[Any]:
        """Return one or more `DeploymentSpec` objects for multi-site TreeHoster management."""
        return []


def resolve_data_dir(data_dir=None) -> Path | None:
    """Resolve the configured external data directory (arg > settings.TREEHOSTER_DATA_DIR)."""
    raw = data_dir if data_dir is not None else getattr(settings, 'TREEHOSTER_DATA_DIR', '')
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


def _parse_plugin_spec(spec: str) -> tuple[str, str | None]:
    """Split a plugin spec into `(target, attr_name)` while keeping Windows/POSIX paths safe."""
    raw = spec.strip()
    if ':' in raw:
        left, right = raw.rsplit(':', 1)
        if right and right.isidentifier():
            return left.strip(), right.strip()
    return raw, None


def _extract_plugins_from_module(module, attr_name: str | None = None) -> list[ImportPlugin]:
    if attr_name:
        obj = getattr(module, attr_name)
        if isinstance(obj, ImportPlugin):
            return [obj]
        if inspect.isclass(obj) and issubclass(obj, ImportPlugin):
            return [obj()]
        if callable(obj):
            result = obj()
            return list(result) if isinstance(result, (list, tuple)) else [result]
        raise TypeError(f'Plugin attribute "{attr_name}" in {module.__name__} is not an ImportPlugin.')

    get_plugins_fn = getattr(module, 'get_plugins', None)
    if callable(get_plugins_fn):
        result = get_plugins_fn()
        return list(result) if isinstance(result, (list, tuple)) else [result]

    for attr in ('PLUGIN', 'IMPORTER'):
        instance = getattr(module, attr, None)
        if isinstance(instance, ImportPlugin):
            return [instance]

    discovered = []
    for _, obj in inspect.getmembers(module, inspect.isclass):
        if (
            obj is not ImportPlugin
            and issubclass(obj, ImportPlugin)
            and obj.__module__ == module.__name__
            and not inspect.isabstract(obj)
        ):
            discovered.append(obj())
    return discovered


def _load_module_from_file(file_path: Path, index: int):
    resolved = file_path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f'Importer plugin file not found: {resolved}')

    parent_dir = str(resolved.parent)
    added_to_path = False
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)
        added_to_path = True

    module_name = f'treehoster_ext_plugin_{index}_{resolved.stem}'
    try:
        spec = importlib.util.spec_from_file_location(module_name, str(resolved))
        if spec is None or spec.loader is None:
            raise ImportError(f'Could not load Python module from {resolved}')
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        if added_to_path and parent_dir in sys.path:
            sys.path.remove(parent_dir)


def load_plugins(data_dir=None, plugin_specs=None) -> list[ImportPlugin]:
    """Load all configured `ImportPlugin` instances from declarative YAML/TOML configs,
    `plugin_specs`, `settings.TREEHOSTER_IMPORTER`, and `<data_dir>/importer.py`.
    """
    from trees.config_loader import DeclarativeDataPlugin, has_declarative_configs

    resolved_data_dir = resolve_data_dir(data_dir)
    specs: list[str] = []

    if plugin_specs:
        for item in plugin_specs:
            if item:
                specs.extend(part.strip() for part in str(item).split(',') if part.strip())
    else:
        env_specs = getattr(settings, 'TREEHOSTER_IMPORTER', '') or ''
        specs.extend(part.strip() for part in env_specs.split(',') if part.strip())

    # Auto-discover <data_dir>/importer.py if present and not already listed
    if resolved_data_dir is not None:
        default_script = resolved_data_dir / 'importer.py'
        if default_script.is_file():
            already_listed = False
            for s in specs:
                target, _ = _parse_plugin_spec(s)
                if target.endswith('.py') or '/' in target or '\\' in target:
                    try:
                        if Path(target).expanduser().resolve() == default_script.resolve():
                            already_listed = True
                            break
                    except OSError:
                        pass
            if not already_listed:
                specs.insert(0, str(default_script))

    plugins: list[ImportPlugin] = []
    if resolved_data_dir is not None and has_declarative_configs(resolved_data_dir):
        plugins.append(DeclarativeDataPlugin(resolved_data_dir))

    seen_targets: set[tuple[str, str | None]] = set()

    for idx, spec in enumerate(specs):
        target, attr_name = _parse_plugin_spec(spec)
        is_file_spec = target.endswith('.py') or '/' in target or '\\' in target
        if is_file_spec:
            resolved_path = Path(target).expanduser().resolve()
            dedup_key = (str(resolved_path), attr_name)
            if dedup_key in seen_targets:
                continue
            seen_targets.add(dedup_key)
            module = _load_module_from_file(resolved_path, idx)
        else:
            dedup_key = (target, attr_name)
            if dedup_key in seen_targets:
                continue
            seen_targets.add(dedup_key)
            module = importlib.import_module(target)

        plugins.extend(_extract_plugins_from_module(module, attr_name=attr_name))

    return plugins


def resolve_fixture_paths(
    plugins: list[ImportPlugin] | None = None,
    data_dir=None,
    fixture_names: tuple[str, ...] = DEFAULT_FIXTURE_NAMES,
    deployment=None,
    stdout=None,
) -> list[tuple[str, Path]]:
    """Resolve ordered `(fixture_name, Path)` pairs for `rebuild_db`.

    Priority for each logical fixture name (`site`, `group`, `user`):
      1. Path in `deployment.fixture_overrides` (if an active deployment defines one)
      2. Path returned by a loaded plugin's `get_fixture_paths(context)`
      3. `<data_dir>/fixtures/<name>.json` if it exists
      4. `<BASE_DIR>/fixtures/<name>.json` (open-source default)
    """
    resolved_data_dir = resolve_data_dir(data_dir)
    active_plugins = plugins if plugins is not None else load_plugins(data_dir=resolved_data_dir)
    context = ImportContext(data_dir=resolved_data_dir, stdout=stdout, deployment=deployment)

    plugin_overrides: dict[str, Path] = {}
    for plugin in active_plugins:
        overrides = plugin.get_fixture_paths(context) or {}
        for name, path in overrides.items():
            if path:
                plugin_overrides[name] = Path(path).expanduser()

    dep_overrides: dict[str, Path] = {}
    if deployment is not None and getattr(deployment, 'fixture_overrides', None):
        for name, path in deployment.fixture_overrides.items():
            if path:
                dep_overrides[name] = Path(path).expanduser()

    base_fixtures_dir = Path(settings.BASE_DIR) / 'fixtures'
    resolved: list[tuple[str, Path]] = []

    for name in fixture_names:
        if name in dep_overrides and dep_overrides[name].is_file():
            resolved.append((name, dep_overrides[name]))
            continue
        if name in plugin_overrides and plugin_overrides[name].is_file():
            resolved.append((name, plugin_overrides[name]))
            continue
        if resolved_data_dir is not None:
            data_fixture = resolved_data_dir / 'fixtures' / f'{name}.json'
            if data_fixture.is_file():
                resolved.append((name, data_fixture))
                continue
        default_fixture = base_fixtures_dir / f'{name}.json'
        if default_fixture.is_file():
            resolved.append((name, default_fixture))

    return resolved
