"""Declarative YAML and TOML configuration loader, validator, and auto-plugin for TreeHoster.

Allows users to configure an entire TreeHoster data repository (`config.yaml` / `.toml`)
and any number of deployments (`deployments/<slug>/deployment.yaml` / `.toml`) without
writing Python code, while remaining 100% compatible with optional `deployment.py` and
`ImportPlugin` extensions.
"""

from dataclasses import dataclass, field
import datetime
from pathlib import Path
import re
import tomllib
from typing import Any

from django.contrib.auth import get_user_model

from trees.importers.base import (
    GedcomImportJob,
    ImportContext,
    ImportPlugin,
    MediaDeployConfig,
    MediaSource,
    MenuItemSpec,
    PageImageSpec,
    PageSpec,
)
from trees.models import MenuItemTarget, RootScope, Visibility


REPO_CONFIG_FILENAMES = ('config.yaml', 'config.yml', 'config.toml')
DEPLOYMENT_CONFIG_FILENAMES = (
    'deployment.yaml',
    'deployment.yml',
    'deployment.toml',
    'deployment.py',
)
DECLARATIVE_EXTENSIONS = ('.yaml', '.yml', '.toml')

VALID_BASEMAPS = ('archival', 'historical_atlas', 'osm', 'topo', 'offline')
VALID_ROOT_SCOPES = tuple(choice[0] for choice in RootScope.choices)
VALID_MENU_TARGETS = tuple(choice[0] for choice in MenuItemTarget.choices)
VALID_SHARE_ROLES = ('viewer', 'editor')

VISIBILITY_STR_MAP = {
    'public': Visibility.PUBLIC,
    'private': Visibility.PRIVATE,
    'unlisted': Visibility.UNLISTED,
}

TREE_MENU_PRESET: tuple[MenuItemSpec, ...] = (
    MenuItemSpec(label='Info', target_type='tree', sort_order=10),
    MenuItemSpec(label='People', target_type='people', sort_order=20),
    MenuItemSpec(label='Tags', target_type='tags', sort_order=30),
    MenuItemSpec(label='Places', target_type='places', sort_order=40),
    MenuItemSpec(label='Citations', target_type='citations', sort_order=50),
    MenuItemSpec(label='Sources', target_type='sources', sort_order=60),
)

VISUALIZATIONS_MENU_PRESET: tuple[MenuItemSpec, ...] = (
    MenuItemSpec(label='Fan Chart', target_type='fan', sort_order=10),
    MenuItemSpec(label='Hourglass Chart', target_type='hourglass', sort_order=20),
    MenuItemSpec(label='Descendant Tree', target_type='descendants', sort_order=30),
    MenuItemSpec(label='Ancestor Map', target_type='map', sort_order=40),
    MenuItemSpec(label='Lifespan Timeline', target_type='timeline', sort_order=50),
    MenuItemSpec(label='Pedigree Completeness', target_type='completeness', sort_order=60),
    MenuItemSpec(label='Evidence Heatmap', target_type='evidence', sort_order=70),
    MenuItemSpec(label='Origin Flow', target_type='origin_flow', sort_order=80),
    MenuItemSpec(label='Village Network', target_type='migrations', sort_order=90),
    MenuItemSpec(label='Family Constellation', target_type='constellation', sort_order=100),
    MenuItemSpec(label='Time Machine', target_type='time_machine', sort_order=110),
    MenuItemSpec(label='Lineage Stripes', target_type='stripes', sort_order=120),
)

ALLOWED_REPO_CONFIG_KEYS = frozenset({
    'citations_dir',
    'fixtures_dir',
    'place_cache',
    'gedcom_replacements',
    'geo_region_rules',
    'surname_origin_overrides',
    'place_overrides',
    'shares',
    'server_defaults',
})

ALLOWED_SERVER_KEYS = frozenset({
    'host',
    'user',
    'project_dir',
    'ssh_port',
    'ssh_key',
    'code_subdir',
    'venv_subdir',
    'static_subdir',
    'media_subdir',
    'db_name',
    'remote_group',
    'gunicorn_service',
    'gunicorn_socket',
    'ssl_cert_path',
    'ssl_key_path',
    'www_alias',
    'extra_rsync_args',
})

ALLOWED_DEPLOYMENT_KEYS = frozenset({
    'slug',
    'domain',
    'title',
    'subtitle',
    'copyright',
    'head_html',
    'contact',
    'contact_name',
    'contact_bio',
    'contact_email',
    'require_login',
    'enable_login',
    'default_basemap',
    'home_page',
    'home_page_slug',
    'primary_tree',
    'primary_tree_name',
    'include_citations',
    'include_user_fixtures',
    'fixture_overrides',
    'trees',
    'import_jobs',
    'pages',
    'page_images',
    'menu',
    'menu_items',
    'server',
    'extra_env',
    'options',
})

ALLOWED_TREE_KEYS = frozenset({
    'gedcom',
    'gedcom_path',
    'owner',
    'owner_username',
    'name',
    'tree_name',
    'slug',
    'tree_slug',
    'citations',
    'citations_slug',
    'citations_xml_dir',
    'citations_img_dir',
    'import_citations',
    'visibility',
    'root_person',
    'root_person_spec',
    'me_person',
    'me_person_spec',
    'root_scope',
    'prune_to_root',
    'shares',
    'excluded_people',
    'options',
})

ALLOWED_PAGE_KEYS = frozenset({
    'slug',
    'title',
    'short_title',
    'summary',
    'dir',
    'page_dir',
    'html_path',
    'body_html',
    'preview_html_path',
    'preview_html',
    'tree',
    'tree_name',
    'visibility',
    'show_in_footer',
    'show_gallery',
    'pub_date',
    'sort_order',
    'related_people',
    'related_person_atids',
    'auto_discover_images',
})

ALLOWED_PAGE_IMAGE_KEYS = frozenset({
    'slug',
    'path',
    'image_path',
    'page',
    'page_slug',
    'alt_text',
    'caption',
    'sort_order',
})

ALLOWED_MENU_KEYS = frozenset({
    'label',
    'preset',
    'type',
    'target_type',
    'page',
    'page_slug',
    'tree',
    'tree_name',
    'url',
    'custom_url',
    'sort_order',
    'is_visible',
    'open_in_new_tab',
    'children',
})


class ConfigValidationError(ValueError):
    """Raised when a declarative YAML/TOML config file fails syntax or schema validation."""

    def __init__(self, message: str, *, path: Path | None = None, key: str = ''):
        self.path = path
        self.key = key
        prefix = ''
        if path is not None:
            prefix = str(path)
            if key:
                prefix += f' -> {key}'
            prefix += ': '
        elif key:
            prefix = f'{key}: '
        super().__init__(f'{prefix}{message}')


@dataclass(frozen=True)
class ShareSpec:
    """Declarative viewer/editor grant for a tree."""

    username: str
    role: str = 'viewer'
    can_view_private: bool = True


@dataclass
class DataRepoConfig:
    """Shared declarative data-repository configuration loaded from `<data_dir>/config.{yaml,yml,toml}`."""

    data_dir: Path
    source_path: Path | None = None
    citations_dir: Path | None = None
    fixtures_dir: Path | None = None
    place_cache: Path | None = None
    gedcom_replacements: tuple[tuple[str, str], ...] = ()
    geo_region_rules: dict[str, tuple[str, ...]] = field(default_factory=dict)
    surname_origin_overrides: dict[str, str] = field(default_factory=dict)
    place_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)
    shares: tuple[ShareSpec, ...] = ()
    server_defaults: dict[str, Any] = field(default_factory=dict)


def parse_config_file(path: Path) -> dict[str, Any]:
    """Parse a `.yaml`, `.yml`, or `.toml` file and return its top-level mapping."""
    resolved = Path(path).expanduser()
    if not resolved.is_file():
        raise ConfigValidationError('Config file not found.', path=resolved)

    ext = resolved.suffix.lower()
    raw_text = resolved.read_text(encoding='utf-8')
    if ext in ('.yaml', '.yml'):
        try:
            import yaml
        except ImportError as ex:
            raise ConfigValidationError(
                'PyYAML is required to load YAML config files. Install with `pip install PyYAML` '
                'or use TOML (`.toml`) instead.',
                path=resolved,
            ) from ex
        try:
            parsed = yaml.safe_load(raw_text)
        except yaml.YAMLError as ex:
            raise ConfigValidationError(f'Invalid YAML syntax: {ex}', path=resolved) from ex
        if parsed is None:
            return {}
        if not isinstance(parsed, dict):
            raise ConfigValidationError('Top-level YAML document must be a mapping.', path=resolved)
        return parsed

    if ext == '.toml':
        try:
            parsed = tomllib.loads(raw_text)
        except tomllib.TOMLDecodeError as ex:
            raise ConfigValidationError(f'Invalid TOML syntax: {ex}', path=resolved) from ex
        if not isinstance(parsed, dict):
            raise ConfigValidationError('Top-level TOML document must be a table.', path=resolved)
        return parsed

    raise ConfigValidationError(
        f'Unsupported config file extension "{ext}". Use .yaml, .yml, or .toml.',
        path=resolved,
    )


def _check_unknown_keys(
    mapping: dict[str, Any],
    allowed: frozenset[str],
    *,
    path: Path,
    key_prefix: str = '',
) -> None:
    unknown = sorted(set(mapping.keys()) - allowed)
    if unknown:
        joined = ', '.join(unknown)
        raise ConfigValidationError(
            f'Unknown key(s): {joined}',
            path=path,
            key=key_prefix,
        )


def _require_bool(val: Any, *, path: Path, key: str) -> bool:
    if isinstance(val, bool):
        return val
    raise ConfigValidationError(f'Expected boolean (true/false), got {type(val).__name__}.', path=path, key=key)


def _require_int(val: Any, *, path: Path, key: str) -> int:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    raise ConfigValidationError(f'Expected integer, got {type(val).__name__}.', path=path, key=key)


def _require_str(val: Any, *, path: Path, key: str, allow_empty: bool = True) -> str:
    if not isinstance(val, str):
        raise ConfigValidationError(f'Expected string, got {type(val).__name__}.', path=path, key=key)
    if not allow_empty and not val.strip():
        raise ConfigValidationError('Must be a non-empty string.', path=path, key=key)
    return val


def _parse_visibility(val: Any, *, path: Path, key: str, default: int | None = None) -> int | None:
    if val is None:
        return default
    if isinstance(val, int) and not isinstance(val, bool):
        if val in (Visibility.PUBLIC, Visibility.PRIVATE, Visibility.UNLISTED):
            return val
        raise ConfigValidationError(
            f'Invalid visibility "{val}". Use public (0), private (1), or unlisted (2).',
            path=path,
            key=key,
        )
    if isinstance(val, str):
        cleaned = val.strip().lower()
        if cleaned in VISIBILITY_STR_MAP:
            return int(VISIBILITY_STR_MAP[cleaned])
        raise ConfigValidationError(
            f'Invalid visibility "{val}". Use public, private, or unlisted.',
            path=path,
            key=key,
        )
    raise ConfigValidationError(
        'Visibility must be "public", "private", "unlisted", or 0/1/2.',
        path=path,
        key=key,
    )


def _parse_pub_date_value(val: Any, *, path: Path, key: str) -> str | None:
    if val is None or val == '':
        return None
    if isinstance(val, datetime.datetime):
        return val.date().isoformat()
    if isinstance(val, datetime.date):
        return val.isoformat()
    if isinstance(val, str):
        cleaned = val.strip()
        try:
            datetime.date.fromisoformat(cleaned)
        except ValueError as ex:
            raise ConfigValidationError(
                f'Invalid pub_date "{val}". Use ISO YYYY-MM-DD format.',
                path=path,
                key=key,
            ) from ex
        return cleaned
    raise ConfigValidationError('pub_date must be a YYYY-MM-DD date string.', path=path, key=key)


def _resolve_path(raw: str | Path, base_dir: Path) -> Path:
    p = Path(str(raw)).expanduser()
    if p.is_absolute():
        return p
    return (base_dir / p).resolve()


def _parse_shares(raw_shares: Any, *, path: Path, key: str) -> tuple[ShareSpec, ...]:
    if raw_shares is None:
        return ()
    if not isinstance(raw_shares, list):
        raise ConfigValidationError('Expected a list of share objects.', path=path, key=key)
    shares: list[ShareSpec] = []
    for idx, item in enumerate(raw_shares):
        item_key = f'{key}[{idx}]'
        if not isinstance(item, dict):
            raise ConfigValidationError('Each share must be a mapping.', path=path, key=item_key)
        _check_unknown_keys(
            item,
            frozenset({'username', 'role', 'can_view_private'}),
            path=path,
            key_prefix=item_key,
        )
        username = _require_str(item.get('username'), path=path, key=f'{item_key}.username', allow_empty=False).strip()
        role = _require_str(item.get('role', 'viewer'), path=path, key=f'{item_key}.role').strip().lower()
        if role not in VALID_SHARE_ROLES:
            raise ConfigValidationError(
                f'Invalid share role "{role}". Expected one of: {", ".join(VALID_SHARE_ROLES)}.',
                path=path,
                key=f'{item_key}.role',
            )
        can_view_private = _require_bool(
            item.get('can_view_private', True),
            path=path,
            key=f'{item_key}.can_view_private',
        )
        shares.append(ShareSpec(username=username, role=role, can_view_private=can_view_private))
    return tuple(shares)


def _validate_server_dict(raw: Any, *, path: Path, key: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigValidationError('Expected a mapping of server settings.', path=path, key=key)
    _check_unknown_keys(raw, ALLOWED_SERVER_KEYS, path=path, key_prefix=key)
    cleaned: dict[str, Any] = {}
    for k, v in raw.items():
        if v is None:
            continue
        subkey = f'{key}.{k}'
        if k == 'ssh_port':
            cleaned[k] = _require_int(v, path=path, key=subkey)
        elif k == 'www_alias':
            cleaned[k] = _require_bool(v, path=path, key=subkey)
        elif k == 'extra_rsync_args':
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise ConfigValidationError('Expected a list of strings.', path=path, key=subkey)
            cleaned[k] = tuple(v)
        else:
            cleaned[k] = _require_str(v, path=path, key=subkey)
    return cleaned


def find_repo_config_file(data_dir: Path | None) -> Path | None:
    """Return `<data_dir>/config.{yaml,yml,toml}` if present; error if multiple exist."""
    if data_dir is None:
        return None
    root = Path(data_dir).expanduser().resolve()
    if not root.is_dir():
        return None
    matches = [root / name for name in REPO_CONFIG_FILENAMES if (root / name).is_file()]
    if len(matches) > 1:
        names = ', '.join(p.name for p in matches)
        raise ConfigValidationError(
            f'Multiple shared config files found ({names}). Keep only one.',
            path=root,
        )
    return matches[0] if matches else None


def find_deployment_config_file(dep_dir: Path) -> Path | None:
    """Return the single deployment config file in `dep_dir`, or None; error if ambiguous."""
    if not dep_dir.is_dir():
        return None
    matches = [dep_dir / name for name in DEPLOYMENT_CONFIG_FILENAMES if (dep_dir / name).is_file()]
    if len(matches) > 1:
        names = ', '.join(p.name for p in matches)
        raise ConfigValidationError(
            f'Multiple deployment config files found ({names}). Keep only one.',
            path=dep_dir,
        )
    return matches[0] if matches else None


def has_declarative_configs(data_dir: Path | None) -> bool:
    """Return True if `data_dir` has a `config.{yaml,yml,toml}` or any declarative deployment."""
    if data_dir is None:
        return False
    root = Path(data_dir).expanduser().resolve()
    if not root.is_dir():
        return False
    if find_repo_config_file(root) is not None:
        return True
    deps_dir = root / 'deployments'
    if deps_dir.is_dir():
        for child in deps_dir.iterdir():
            if not child.is_dir():
                continue
            cfg = find_deployment_config_file(child)
            if cfg is not None and cfg.suffix.lower() in DECLARATIVE_EXTENSIONS:
                return True
    return False


def load_data_repo_config(data_dir: Path) -> DataRepoConfig:
    """Load `<data_dir>/config.{yaml,yml,toml}` (or convention-based defaults if absent)."""
    root = Path(data_dir).expanduser().resolve()
    cfg_path = find_repo_config_file(root)
    if cfg_path is None:
        default_citations = root / 'citations'
        default_fixtures = root / 'fixtures'
        default_cache = root / 'place_coords.json'
        return DataRepoConfig(
            data_dir=root,
            source_path=None,
            citations_dir=default_citations if default_citations.is_dir() else None,
            fixtures_dir=default_fixtures if default_fixtures.is_dir() else None,
            place_cache=default_cache if default_cache.is_file() else None,
        )

    raw = parse_config_file(cfg_path)
    _check_unknown_keys(raw, ALLOWED_REPO_CONFIG_KEYS, path=cfg_path)

    citations_dir: Path | None = None
    if raw.get('citations_dir'):
        citations_dir = _resolve_path(_require_str(raw['citations_dir'], path=cfg_path, key='citations_dir'), root)
    elif (root / 'citations').is_dir():
        citations_dir = root / 'citations'

    fixtures_dir: Path | None = None
    if raw.get('fixtures_dir'):
        fixtures_dir = _resolve_path(_require_str(raw['fixtures_dir'], path=cfg_path, key='fixtures_dir'), root)
    elif (root / 'fixtures').is_dir():
        fixtures_dir = root / 'fixtures'

    place_cache: Path | None = None
    if raw.get('place_cache'):
        place_cache = _resolve_path(_require_str(raw['place_cache'], path=cfg_path, key='place_cache'), root)
    elif (root / 'place_coords.json').is_file():
        place_cache = root / 'place_coords.json'

    replacements: list[tuple[str, str]] = []
    raw_repls = raw.get('gedcom_replacements')
    if raw_repls is not None:
        if not isinstance(raw_repls, list):
            raise ConfigValidationError('Expected a list of replacement rules.', path=cfg_path, key='gedcom_replacements')
        for idx, item in enumerate(raw_repls):
            ikey = f'gedcom_replacements[{idx}]'
            if isinstance(item, dict):
                _check_unknown_keys(item, frozenset({'pattern', 'replace'}), path=cfg_path, key_prefix=ikey)
                pat = _require_str(item.get('pattern'), path=cfg_path, key=f'{ikey}.pattern', allow_empty=False)
                rep = _require_str(item.get('replace', ''), path=cfg_path, key=f'{ikey}.replace')
            elif isinstance(item, list) and len(item) == 2:
                pat = _require_str(item[0], path=cfg_path, key=f'{ikey}[0]', allow_empty=False)
                rep = _require_str(item[1], path=cfg_path, key=f'{ikey}[1]')
            else:
                raise ConfigValidationError(
                    'Each replacement must be {pattern: ..., replace: ...} or [pattern, replace].',
                    path=cfg_path,
                    key=ikey,
                )
            try:
                re.compile(pat)
            except re.error as ex:
                raise ConfigValidationError(f'Invalid regex pattern: {ex}', path=cfg_path, key=f'{ikey}.pattern') from ex
            replacements.append((pat, rep))

    geo_rules: dict[str, tuple[str, ...]] = {}
    raw_geo = raw.get('geo_region_rules')
    if raw_geo is not None:
        if not isinstance(raw_geo, dict):
            raise ConfigValidationError('Expected a mapping of country -> list of markers.', path=cfg_path, key='geo_region_rules')
        for country, markers in raw_geo.items():
            if not isinstance(country, str) or not country.strip():
                raise ConfigValidationError('Country key must be a non-empty string.', path=cfg_path, key='geo_region_rules')
            if not isinstance(markers, list) or not all(isinstance(m, str) for m in markers):
                raise ConfigValidationError(
                    'Markers must be a list of strings.',
                    path=cfg_path,
                    key=f'geo_region_rules.{country}',
                )
            geo_rules[country.strip()] = tuple(m.strip().lower() for m in markers if m.strip())

    surname_overrides: dict[str, str] = {}
    raw_surnames = raw.get('surname_origin_overrides')
    if raw_surnames is not None:
        if not isinstance(raw_surnames, dict):
            raise ConfigValidationError(
                'Expected a mapping of surname -> 3-letter country code.',
                path=cfg_path,
                key='surname_origin_overrides',
            )
        for surname, code in raw_surnames.items():
            if not isinstance(surname, str) or not surname.strip():
                raise ConfigValidationError('Surname key must be a non-empty string.', path=cfg_path, key='surname_origin_overrides')
            clean_code = _require_str(
                code,
                path=cfg_path,
                key=f'surname_origin_overrides.{surname}',
                allow_empty=False,
            ).strip().lower()
            surname_overrides[surname.strip()] = clean_code

    place_overrides: dict[str, dict[str, Any]] = {}
    raw_places = raw.get('place_overrides')
    if raw_places is not None:
        if not isinstance(raw_places, dict):
            raise ConfigValidationError('Expected a mapping of place name -> {lat, lng, ...}.', path=cfg_path, key='place_overrides')
        for place_name, coords in raw_places.items():
            pkey = f'place_overrides.{place_name}'
            if not isinstance(coords, dict):
                raise ConfigValidationError('Expected a mapping with lat/lng.', path=cfg_path, key=pkey)
            if 'lat' not in coords or 'lng' not in coords:
                raise ConfigValidationError('Must include both "lat" and "lng".', path=cfg_path, key=pkey)
            try:
                float(coords['lat'])
                float(coords['lng'])
            except (TypeError, ValueError) as ex:
                raise ConfigValidationError('lat and lng must be numeric.', path=cfg_path, key=pkey) from ex
            place_overrides[str(place_name)] = dict(coords)

    shares = _parse_shares(raw.get('shares'), path=cfg_path, key='shares')
    server_defaults = _validate_server_dict(raw.get('server_defaults'), path=cfg_path, key='server_defaults')

    return DataRepoConfig(
        data_dir=root,
        source_path=cfg_path,
        citations_dir=citations_dir,
        fixtures_dir=fixtures_dir,
        place_cache=place_cache,
        gedcom_replacements=tuple(replacements),
        geo_region_rules=geo_rules,
        surname_origin_overrides=surname_overrides,
        place_overrides=place_overrides,
        shares=shares,
        server_defaults=server_defaults,
    )


def _parse_person_spec(val: Any, *, path: Path, key: str, allow_empty_str: bool = False) -> str | dict[str, Any] | None:
    if val is None:
        return None
    if val is False and allow_empty_str:
        return ''
    if isinstance(val, str):
        return val if allow_empty_str else (val.strip() or None)
    if isinstance(val, dict):
        allowed = frozenset({'atid', 'given_name', 'family_name', 'birth_year'})
        _check_unknown_keys(val, allowed, path=path, key_prefix=key)
        cleaned: dict[str, Any] = {}
        for k in ('atid', 'given_name', 'family_name'):
            if k in val and val[k] is not None:
                cleaned[k] = _require_str(val[k], path=path, key=f'{key}.{k}')
        if 'birth_year' in val and val['birth_year'] is not None:
            by = val['birth_year']
            if isinstance(by, int) and not isinstance(by, bool):
                cleaned['birth_year'] = by
            elif isinstance(by, str) and by.strip().isdigit():
                cleaned['birth_year'] = int(by.strip())
            else:
                raise ConfigValidationError('birth_year must be a 4-digit year integer.', path=path, key=f'{key}.birth_year')
        return cleaned
    raise ConfigValidationError(
        'Person spec must be a string ("Jane Doe 1870" or "@I123@") or mapping ({given_name, family_name, birth_year}).',
        path=path,
        key=key,
    )


def _parse_menu_item(
    raw: Any,
    *,
    path: Path,
    key: str,
    default_sort: int,
    allow_children: bool = True,
) -> MenuItemSpec:
    if not isinstance(raw, dict):
        raise ConfigValidationError('Menu item must be a mapping.', path=path, key=key)
    _check_unknown_keys(raw, ALLOWED_MENU_KEYS, path=path, key_prefix=key)

    label = _require_str(raw.get('label'), path=path, key=f'{key}.label', allow_empty=False).strip()
    sort_order = _require_int(raw.get('sort_order', default_sort), path=path, key=f'{key}.sort_order')
    is_visible = _require_bool(raw.get('is_visible', True), path=path, key=f'{key}.is_visible')
    open_in_new_tab = _require_bool(raw.get('open_in_new_tab', False), path=path, key=f'{key}.open_in_new_tab')

    page_slug = raw.get('page', raw.get('page_slug'))
    if page_slug is not None:
        page_slug = _require_str(page_slug, path=path, key=f'{key}.page').strip() or None
    tree_name = raw.get('tree', raw.get('tree_name'))
    if tree_name is not None:
        tree_name = _require_str(tree_name, path=path, key=f'{key}.tree').strip() or None
    custom_url = _require_str(raw.get('url', raw.get('custom_url', '')), path=path, key=f'{key}.url').strip()

    preset = raw.get('preset')
    raw_children = raw.get('children')
    children: list[MenuItemSpec] = []

    if preset is not None:
        if not allow_children:
            raise ConfigValidationError('Nested menu presets are not supported.', path=path, key=f'{key}.preset')
        preset_name = _require_str(preset, path=path, key=f'{key}.preset', allow_empty=False).strip().lower()
        if preset_name == 'tree':
            children.extend(TREE_MENU_PRESET)
        elif preset_name == 'visualizations':
            children.extend(VISUALIZATIONS_MENU_PRESET)
        else:
            raise ConfigValidationError(
                f'Unknown menu preset "{preset_name}". Supported presets: tree, visualizations.',
                path=path,
                key=f'{key}.preset',
            )

    if raw_children is not None:
        if not allow_children:
            raise ConfigValidationError('Only 1 level of dropdown nesting is supported.', path=path, key=f'{key}.children')
        if not isinstance(raw_children, list):
            raise ConfigValidationError('Expected a list of child menu items.', path=path, key=f'{key}.children')
        for idx, child_raw in enumerate(raw_children):
            children.append(
                _parse_menu_item(
                    child_raw,
                    path=path,
                    key=f'{key}.children[{idx}]',
                    default_sort=(idx + 1) * 10,
                    allow_children=False,
                )
            )

    explicit_type = raw.get('type', raw.get('target_type'))
    if explicit_type is not None:
        target_type = _require_str(explicit_type, path=path, key=f'{key}.type', allow_empty=False).strip().lower()
    elif children:
        target_type = 'dropdown'
    elif page_slug:
        target_type = 'page'
    elif custom_url:
        target_type = 'url'
    else:
        raise ConfigValidationError(
            'Specify "type" (e.g. search, fan, contact, page_index), "page", "url", "preset", or "children".',
            path=path,
            key=key,
        )

    if target_type not in VALID_MENU_TARGETS:
        raise ConfigValidationError(
            f'Invalid menu target type "{target_type}". Expected one of: {", ".join(VALID_MENU_TARGETS)}.',
            path=path,
            key=f'{key}.type',
        )

    return MenuItemSpec(
        label=label,
        target_type=target_type,
        page_slug=page_slug,
        tree_name=tree_name,
        custom_url=custom_url,
        sort_order=sort_order,
        is_visible=is_visible,
        open_in_new_tab=open_in_new_tab,
        children=tuple(children),
    )


def load_deployment_config(
    config_path: Path,
    *,
    data_dir: Path | None = None,
    repo_config: DataRepoConfig | None = None,
):
    """Parse and validate a `deployment.{yaml,yml,toml}` file into a `DeploymentSpec`."""
    from trees.deployments import DeploymentSpec, ServerDeployTarget, validate_deployment_slug

    resolved_cfg = Path(config_path).expanduser().resolve()
    dep_dir = resolved_cfg.parent
    resolved_data_dir = (
        Path(data_dir).expanduser().resolve()
        if data_dir is not None
        else (dep_dir.parent.parent if dep_dir.parent.name == 'deployments' else dep_dir)
    )
    if repo_config is None:
        repo_config = load_data_repo_config(resolved_data_dir)

    raw = parse_config_file(resolved_cfg)
    _check_unknown_keys(raw, ALLOWED_DEPLOYMENT_KEYS, path=resolved_cfg)

    slug_raw = raw.get('slug', dep_dir.name)
    slug = validate_deployment_slug(_require_str(slug_raw, path=resolved_cfg, key='slug', allow_empty=False))
    domain = _require_str(raw.get('domain'), path=resolved_cfg, key='domain', allow_empty=False).strip()
    title = _require_str(raw.get('title'), path=resolved_cfg, key='title', allow_empty=False).strip()
    subtitle = _require_str(raw.get('subtitle', ''), path=resolved_cfg, key='subtitle')
    copyright_text = _require_str(raw.get('copyright', ''), path=resolved_cfg, key='copyright')
    head_html = _require_str(raw.get('head_html', ''), path=resolved_cfg, key='head_html')

    contact_raw = raw.get('contact')
    contact_name = _require_str(raw.get('contact_name', ''), path=resolved_cfg, key='contact_name')
    contact_bio = _require_str(raw.get('contact_bio', ''), path=resolved_cfg, key='contact_bio')
    contact_email = _require_str(raw.get('contact_email', ''), path=resolved_cfg, key='contact_email')
    if contact_raw is not None:
        if not isinstance(contact_raw, dict):
            raise ConfigValidationError('contact must be a mapping ({name, bio, email}).', path=resolved_cfg, key='contact')
        _check_unknown_keys(contact_raw, frozenset({'name', 'bio', 'email'}), path=resolved_cfg, key_prefix='contact')
        if 'name' in contact_raw and contact_raw['name'] is not None:
            contact_name = _require_str(contact_raw['name'], path=resolved_cfg, key='contact.name')
        if 'bio' in contact_raw and contact_raw['bio'] is not None:
            contact_bio = _require_str(contact_raw['bio'], path=resolved_cfg, key='contact.bio')
        if 'email' in contact_raw and contact_raw['email'] is not None:
            contact_email = _require_str(contact_raw['email'], path=resolved_cfg, key='contact.email')

    require_login = _require_bool(raw.get('require_login', False), path=resolved_cfg, key='require_login')
    enable_login = _require_bool(raw.get('enable_login', True), path=resolved_cfg, key='enable_login')

    default_basemap = _require_str(
        raw.get('default_basemap', 'archival'),
        path=resolved_cfg,
        key='default_basemap',
    ).strip().lower() or 'archival'
    if default_basemap not in VALID_BASEMAPS:
        raise ConfigValidationError(
            f'Invalid default_basemap "{default_basemap}". Expected one of: {", ".join(VALID_BASEMAPS)}.',
            path=resolved_cfg,
            key='default_basemap',
        )

    home_page_slug = raw.get('home_page', raw.get('home_page_slug'))
    if home_page_slug is not None:
        home_page_slug = _require_str(home_page_slug, path=resolved_cfg, key='home_page').strip() or None

    primary_tree_name = raw.get('primary_tree', raw.get('primary_tree_name'))
    if primary_tree_name is not None:
        primary_tree_name = _require_str(primary_tree_name, path=resolved_cfg, key='primary_tree').strip() or None

    include_citations = _require_bool(raw.get('include_citations', True), path=resolved_cfg, key='include_citations')
    include_user_fixtures = _require_bool(
        raw.get('include_user_fixtures', True),
        path=resolved_cfg,
        key='include_user_fixtures',
    )

    fixture_overrides: dict[str, Path] = {}
    raw_fix = raw.get('fixture_overrides')
    if raw_fix is not None:
        if not isinstance(raw_fix, dict):
            raise ConfigValidationError('fixture_overrides must be a mapping.', path=resolved_cfg, key='fixture_overrides')
        for fname, fpath in raw_fix.items():
            fstr = _require_str(fpath, path=resolved_cfg, key=f'fixture_overrides.{fname}', allow_empty=False)
            base = dep_dir if fstr.startswith('./') or fstr.startswith('../') else resolved_data_dir
            fixture_overrides[str(fname)] = _resolve_path(fstr, base)

    # Trees / import_jobs
    raw_trees = raw.get('trees', raw.get('import_jobs', []))
    if raw_trees is None:
        raw_trees = []
    if not isinstance(raw_trees, list):
        raise ConfigValidationError('trees must be a list.', path=resolved_cfg, key='trees')

    import_jobs: list[GedcomImportJob] = []
    for idx, titem in enumerate(raw_trees):
        tkey = f'trees[{idx}]'
        if not isinstance(titem, dict):
            raise ConfigValidationError('Each tree entry must be a mapping.', path=resolved_cfg, key=tkey)
        _check_unknown_keys(titem, ALLOWED_TREE_KEYS, path=resolved_cfg, key_prefix=tkey)

        ged_raw = titem.get('gedcom', titem.get('gedcom_path'))
        ged_str = _require_str(ged_raw, path=resolved_cfg, key=f'{tkey}.gedcom', allow_empty=False)
        ged_base = dep_dir if ged_str.startswith('./') or ged_str.startswith('../') else resolved_data_dir
        gedcom_path = _resolve_path(ged_str, ged_base)

        owner_raw = titem.get('owner', titem.get('owner_username', 'admin'))
        owner_username = _require_str(owner_raw, path=resolved_cfg, key=f'{tkey}.owner', allow_empty=False).strip()

        t_name = titem.get('name', titem.get('tree_name'))
        if t_name is not None:
            t_name = _require_str(t_name, path=resolved_cfg, key=f'{tkey}.name').strip() or None

        t_slug = titem.get('slug', titem.get('tree_slug'))
        if t_slug is not None:
            t_slug = _require_str(t_slug, path=resolved_cfg, key=f'{tkey}.slug').strip() or None

        c_slug = titem.get('citations', titem.get('citations_slug'))
        if c_slug is not None:
            c_slug = _require_str(c_slug, path=resolved_cfg, key=f'{tkey}.citations').strip() or None

        visibility = _parse_visibility(titem.get('visibility'), path=resolved_cfg, key=f'{tkey}.visibility', default=None)
        root_spec = _parse_person_spec(
            titem.get('root_person', titem.get('root_person_spec')),
            path=resolved_cfg,
            key=f'{tkey}.root_person',
        )
        me_key_present = ('me_person' in titem) or ('me_person_spec' in titem)
        me_raw = titem.get('me_person', titem.get('me_person_spec')) if me_key_present else None
        me_spec = _parse_person_spec(
            me_raw,
            path=resolved_cfg,
            key=f'{tkey}.me_person',
            allow_empty_str=True,
        )

        root_scope = _require_str(
            titem.get('root_scope', RootScope.ALL),
            path=resolved_cfg,
            key=f'{tkey}.root_scope',
        ).strip().lower() or RootScope.ALL
        if root_scope not in VALID_ROOT_SCOPES:
            raise ConfigValidationError(
                f'Invalid root_scope "{root_scope}". Expected one of: {", ".join(VALID_ROOT_SCOPES)}.',
                path=resolved_cfg,
                key=f'{tkey}.root_scope',
            )
        prune_to_root = _require_bool(titem.get('prune_to_root', False), path=resolved_cfg, key=f'{tkey}.prune_to_root')

        job_options: dict[str, Any] = {}
        if titem.get('options') is not None:
            if not isinstance(titem['options'], dict):
                raise ConfigValidationError('options must be a mapping.', path=resolved_cfg, key=f'{tkey}.options')
            job_options.update(titem['options'])

        if 'import_citations' in titem and titem['import_citations'] is not None:
            ic_val = titem['import_citations']
            if isinstance(ic_val, bool):
                job_options['import_citations'] = ic_val
            elif isinstance(ic_val, str) and ic_val.strip().lower() == 'only_matched':
                job_options['import_citations'] = 'only_matched'
            else:
                raise ConfigValidationError(
                    'import_citations must be true, false, or "only_matched".',
                    path=resolved_cfg,
                    key=f'{tkey}.import_citations',
                )

        if titem.get('citations_xml_dir'):
            xml_str = _require_str(titem['citations_xml_dir'], path=resolved_cfg, key=f'{tkey}.citations_xml_dir')
            job_options['citations_xml_dir'] = str(_resolve_path(xml_str, resolved_data_dir))
        if titem.get('citations_img_dir'):
            img_str = _require_str(titem['citations_img_dir'], path=resolved_cfg, key=f'{tkey}.citations_img_dir')
            job_options['citations_img_dir'] = str(_resolve_path(img_str, resolved_data_dir))

        tree_shares = _parse_shares(titem.get('shares'), path=resolved_cfg, key=f'{tkey}.shares')
        if tree_shares:
            job_options['shares'] = tree_shares

        if titem.get('excluded_people') is not None:
            raw_excl = titem['excluded_people']
            if not isinstance(raw_excl, list):
                raise ConfigValidationError('excluded_people must be a list.', path=resolved_cfg, key=f'{tkey}.excluded_people')
            excl_pairs: list[tuple[str, str]] = []
            for eidx, ep in enumerate(raw_excl):
                ekey = f'{tkey}.excluded_people[{eidx}]'
                if isinstance(ep, dict):
                    _check_unknown_keys(ep, frozenset({'given_name', 'family_name'}), path=resolved_cfg, key_prefix=ekey)
                    gn = _require_str(ep.get('given_name'), path=resolved_cfg, key=f'{ekey}.given_name', allow_empty=False)
                    fn = _require_str(ep.get('family_name'), path=resolved_cfg, key=f'{ekey}.family_name', allow_empty=False)
                    excl_pairs.append((gn, fn))
                elif isinstance(ep, list) and len(ep) == 2:
                    gn = _require_str(ep[0], path=resolved_cfg, key=f'{ekey}[0]', allow_empty=False)
                    fn = _require_str(ep[1], path=resolved_cfg, key=f'{ekey}[1]', allow_empty=False)
                    excl_pairs.append((gn, fn))
                else:
                    raise ConfigValidationError(
                        'Each excluded person must be {given_name, family_name} or [given_name, family_name].',
                        path=resolved_cfg,
                        key=ekey,
                    )
            job_options['excluded_people'] = tuple(excl_pairs)

        import_jobs.append(
            GedcomImportJob(
                gedcom_path=gedcom_path,
                owner_username=owner_username,
                tree_name=t_name,
                tree_slug=t_slug,
                citations_slug=c_slug,
                visibility=visibility,
                root_person_spec=root_spec,
                me_person_spec=me_spec,
                root_scope=root_scope,
                prune_to_root=prune_to_root,
                options=job_options,
            )
        )

    # Pages
    raw_pages = raw.get('pages', [])
    if raw_pages is None:
        raw_pages = []
    if not isinstance(raw_pages, list):
        raise ConfigValidationError('pages must be a list.', path=resolved_cfg, key='pages')

    pages: list[PageSpec] = []
    for idx, pitem in enumerate(raw_pages):
        pkey = f'pages[{idx}]'
        if not isinstance(pitem, dict):
            raise ConfigValidationError('Each page entry must be a mapping.', path=resolved_cfg, key=pkey)
        _check_unknown_keys(pitem, ALLOWED_PAGE_KEYS, path=resolved_cfg, key_prefix=pkey)

        pslug = _require_str(pitem.get('slug'), path=resolved_cfg, key=f'{pkey}.slug', allow_empty=False).strip()
        ptitle = _require_str(pitem.get('title'), path=resolved_cfg, key=f'{pkey}.title', allow_empty=False).strip()
        short_title = _require_str(pitem.get('short_title', ''), path=resolved_cfg, key=f'{pkey}.short_title')
        summary = _require_str(pitem.get('summary', ''), path=resolved_cfg, key=f'{pkey}.summary')
        body_html = _require_str(pitem.get('body_html', ''), path=resolved_cfg, key=f'{pkey}.body_html')
        preview_html = _require_str(pitem.get('preview_html', ''), path=resolved_cfg, key=f'{pkey}.preview_html')

        html_path_raw = pitem.get('html_path')
        html_path = (
            _resolve_path(_require_str(html_path_raw, path=resolved_cfg, key=f'{pkey}.html_path'), dep_dir)
            if html_path_raw
            else None
        )
        preview_path_raw = pitem.get('preview_html_path')
        preview_html_path = (
            _resolve_path(_require_str(preview_path_raw, path=resolved_cfg, key=f'{pkey}.preview_html_path'), dep_dir)
            if preview_path_raw
            else None
        )

        page_dir_raw = pitem.get('dir', pitem.get('page_dir'))
        if page_dir_raw:
            page_dir: Path | None = _resolve_path(_require_str(page_dir_raw, path=resolved_cfg, key=f'{pkey}.dir'), dep_dir)
        elif html_path is None and not body_html:
            default_bundle = dep_dir / 'pages' / pslug
            page_dir = default_bundle if default_bundle.is_dir() else None
        else:
            page_dir = None

        tree_name = pitem.get('tree', pitem.get('tree_name'))
        if tree_name is not None:
            tree_name = _require_str(tree_name, path=resolved_cfg, key=f'{pkey}.tree').strip() or None

        pvis = _parse_visibility(
            pitem.get('visibility', 'public'),
            path=resolved_cfg,
            key=f'{pkey}.visibility',
            default=Visibility.PUBLIC,
        )
        show_in_footer = _require_bool(pitem.get('show_in_footer', False), path=resolved_cfg, key=f'{pkey}.show_in_footer')
        show_gallery = _require_bool(pitem.get('show_gallery', False), path=resolved_cfg, key=f'{pkey}.show_gallery')
        pub_date = _parse_pub_date_value(pitem.get('pub_date'), path=resolved_cfg, key=f'{pkey}.pub_date')
        sort_order = _require_int(pitem.get('sort_order', (idx + 1) * 10), path=resolved_cfg, key=f'{pkey}.sort_order')
        auto_discover_images = _require_bool(
            pitem.get('auto_discover_images', True),
            path=resolved_cfg,
            key=f'{pkey}.auto_discover_images',
        )

        rel_people_raw = pitem.get('related_people', pitem.get('related_person_atids', []))
        if rel_people_raw is None:
            rel_people_raw = []
        if not isinstance(rel_people_raw, list) or not all(isinstance(x, str) for x in rel_people_raw):
            raise ConfigValidationError('related_people must be a list of GEDCOM IDs.', path=resolved_cfg, key=f'{pkey}.related_people')

        pages.append(
            PageSpec(
                slug=pslug,
                title=ptitle,
                short_title=short_title,
                summary=summary,
                preview_html=preview_html,
                preview_html_path=preview_html_path,
                body_html=body_html,
                html_path=html_path,
                page_dir=page_dir,
                tree_name=tree_name,
                visibility=pvis if pvis is not None else Visibility.PUBLIC,
                show_in_footer=show_in_footer,
                show_gallery=show_gallery,
                pub_date=pub_date,
                sort_order=sort_order,
                related_person_atids=tuple(rel_people_raw),
                auto_discover_images=auto_discover_images,
            )
        )

    # Page images
    raw_images = raw.get('page_images', [])
    if raw_images is None:
        raw_images = []
    if not isinstance(raw_images, list):
        raise ConfigValidationError('page_images must be a list.', path=resolved_cfg, key='page_images')

    page_images: list[PageImageSpec] = []
    for idx, iitem in enumerate(raw_images):
        ikey = f'page_images[{idx}]'
        if not isinstance(iitem, dict):
            raise ConfigValidationError('Each page_image must be a mapping.', path=resolved_cfg, key=ikey)
        _check_unknown_keys(iitem, ALLOWED_PAGE_IMAGE_KEYS, path=resolved_cfg, key_prefix=ikey)
        islug = _require_str(iitem.get('slug'), path=resolved_cfg, key=f'{ikey}.slug', allow_empty=False).strip()
        ipath_str = _require_str(
            iitem.get('path', iitem.get('image_path')),
            path=resolved_cfg,
            key=f'{ikey}.path',
            allow_empty=False,
        )
        ip_page = iitem.get('page', iitem.get('page_slug'))
        if ip_page is not None:
            ip_page = _require_str(ip_page, path=resolved_cfg, key=f'{ikey}.page').strip() or None
        page_images.append(
            PageImageSpec(
                slug=islug,
                image_path=_resolve_path(ipath_str, dep_dir),
                page_slug=ip_page,
                alt_text=_require_str(iitem.get('alt_text', ''), path=resolved_cfg, key=f'{ikey}.alt_text'),
                caption=_require_str(iitem.get('caption', ''), path=resolved_cfg, key=f'{ikey}.caption'),
                sort_order=_require_int(iitem.get('sort_order', idx * 10), path=resolved_cfg, key=f'{ikey}.sort_order'),
            )
        )

    # Menu items
    raw_menu = raw.get('menu', raw.get('menu_items', []))
    if raw_menu is None:
        raw_menu = []
    if not isinstance(raw_menu, list):
        raise ConfigValidationError('menu must be a list.', path=resolved_cfg, key='menu')
    menu_items = [
        _parse_menu_item(item, path=resolved_cfg, key=f'menu[{idx}]', default_sort=(idx + 1) * 10)
        for idx, item in enumerate(raw_menu)
    ]

    # Server target (merged with shared server_defaults)
    server_target: ServerDeployTarget | None = None
    raw_server = raw.get('server')
    if raw_server is not None:
        dep_server = _validate_server_dict(raw_server, path=resolved_cfg, key='server')
        if dep_server:
            merged_server = dict(repo_config.server_defaults)
            merged_server.update(dep_server)
            for req in ('host', 'user', 'project_dir'):
                if not merged_server.get(req):
                    raise ConfigValidationError(
                        f'Missing required server field "{req}" (define in deployment server or config server_defaults).',
                        path=resolved_cfg,
                        key=f'server.{req}',
                    )
            server_target = ServerDeployTarget(**merged_server)

    # Extra env & options
    extra_env: dict[str, str] = {}
    if raw.get('extra_env') is not None:
        if not isinstance(raw['extra_env'], dict):
            raise ConfigValidationError('extra_env must be a mapping.', path=resolved_cfg, key='extra_env')
        for ek, ev in raw['extra_env'].items():
            extra_env[str(ek)] = str(ev)

    dep_options: dict[str, Any] = {}
    if raw.get('options') is not None:
        if not isinstance(raw['options'], dict):
            raise ConfigValidationError('options must be a mapping.', path=resolved_cfg, key='options')
        dep_options.update(raw['options'])

    return DeploymentSpec(
        slug=slug,
        domain=domain,
        title=title,
        subtitle=subtitle,
        copyright=copyright_text,
        head_html=head_html,
        contact_name=contact_name,
        contact_bio=contact_bio,
        contact_email=contact_email,
        require_login=require_login,
        enable_login=enable_login,
        default_basemap=default_basemap,
        import_jobs=import_jobs,
        pages=pages,
        page_images=page_images,
        menu_items=menu_items,
        home_page_slug=home_page_slug,
        primary_tree_name=primary_tree_name,
        include_citations=include_citations,
        include_user_fixtures=include_user_fixtures,
        fixture_overrides=fixture_overrides,
        server=server_target,
        extra_env=extra_env,
        options=dep_options,
        source_dir=dep_dir,
        config_path=resolved_cfg,
    )


class DeclarativeDataPlugin(ImportPlugin):
    """Built-in ImportPlugin driven entirely by `<data_dir>/config.{yaml,yml,toml}` and declarative deployments."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.repo_config = load_data_repo_config(self.data_dir)

    def get_fixture_paths(self, context: ImportContext) -> dict[str, Path]:
        fixtures: dict[str, Path] = {}
        fdir = self.repo_config.fixtures_dir
        if fdir is not None and fdir.is_dir():
            for name in ('site', 'group', 'user'):
                candidate = fdir / f'{name}.json'
                if candidate.is_file():
                    fixtures[name] = candidate
        return fixtures

    def preprocess_gedcom_text(self, text: str, job: GedcomImportJob, context: ImportContext) -> str:
        for pattern, replacement in self.repo_config.gedcom_replacements:
            text = re.sub(pattern, replacement, text)
        return text

    def get_geo_region_rules(self, job: GedcomImportJob, context: ImportContext) -> dict[str, tuple[str, ...]]:
        return dict(self.repo_config.geo_region_rules)

    def get_surname_origin_overrides(self, job: GedcomImportJob, context: ImportContext) -> dict[str, str]:
        return dict(self.repo_config.surname_origin_overrides)

    def get_place_cache_path(self, context: ImportContext) -> Path | None:
        return self.repo_config.place_cache

    def get_place_overrides(self, context: ImportContext) -> dict[str, dict[str, Any]]:
        return dict(self.repo_config.place_overrides)

    def _resolve_citation_dirs(self, job: GedcomImportJob) -> tuple[Path | None, Path | None]:
        job_opts = job.options or {}
        if job_opts.get('citations_xml_dir'):
            xml_dir = Path(job_opts['citations_xml_dir']).expanduser()
            img_dir = (
                Path(job_opts['citations_img_dir']).expanduser()
                if job_opts.get('citations_img_dir')
                else xml_dir.parent / 'jpg'
            )
            return xml_dir, img_dir

        croot = self.repo_config.citations_dir
        if croot is None or not croot.is_dir():
            return None, None

        slug = (getattr(job, 'citations_slug', None) or getattr(job, 'tree_slug', None) or '').strip()
        if slug:
            tree_cite_root = croot / slug
            if (tree_cite_root / 'xml').is_dir() or (tree_cite_root / 'jpg').is_dir():
                return tree_cite_root / 'xml', tree_cite_root / 'jpg'

        legacy_xml = croot / 'xml'
        if legacy_xml.is_dir():
            return legacy_xml, croot / 'jpg'
        return None, None

    def get_media_sources(self, context: ImportContext) -> list[MediaSource]:
        sources: list[MediaSource] = []
        seen_dirs: set[Path] = set()

        def _add_jpg_dir(candidate: Path) -> None:
            if candidate.is_dir():
                resolved = candidate.resolve()
                if resolved not in seen_dirs:
                    seen_dirs.add(resolved)
                    sources.append(
                        MediaSource(
                            source_dir=candidate,
                            media_subdir='citations',
                            extensions=('.jpg', '.jpeg', '.png', '.webp'),
                        )
                    )

        dep = context.deployment
        if dep is not None and getattr(dep, 'import_jobs', None):
            for job in dep.import_jobs:
                _, img_dir = self._resolve_citation_dirs(job)
                if img_dir is not None:
                    _add_jpg_dir(img_dir)

        croot = self.repo_config.citations_dir
        if not sources and croot is not None and croot.is_dir():
            legacy_jpg = croot / 'jpg'
            if legacy_jpg.is_dir():
                _add_jpg_dir(legacy_jpg)
            for child in sorted(croot.iterdir(), key=lambda p: p.name.lower()):
                if child.is_dir():
                    _add_jpg_dir(child / 'jpg')

        return sources

    def get_media_deploy_config(self, context: ImportContext) -> MediaDeployConfig | None:
        if context.deployment is not None and getattr(context.deployment, 'server', None) is not None:
            return context.deployment.server.to_media_deploy_config()
        sdef = self.repo_config.server_defaults
        if sdef.get('host'):
            return MediaDeployConfig(
                backend='rsync',
                remote_host=sdef.get('host', ''),
                remote_user=sdef.get('user', ''),
                remote_media_dir=f"{sdef['project_dir'].rstrip('/')}/media" if sdef.get('project_dir') else '',
                remote_group=sdef.get('remote_group', ''),
                ssh_port=int(sdef.get('ssh_port', 22)),
                ssh_key=sdef.get('ssh_key', ''),
            )
        return None

    def post_import_tree(self, tree, people: dict, job: GedcomImportJob, context: ImportContext) -> None:
        from trees.importers.citation_archive import import_citation_archive
        from trees.models import Person, TreeAccess, TreeAccessRole

        dep_opts = getattr(context.deployment, 'options', {}) if context.deployment is not None else {}
        job_opts = job.options or {}

        # 1. Apply per-tree shares + repo-level shares when opted into
        active_shares: list[ShareSpec] = list(job_opts.get('shares') or ())
        if dep_opts.get('grant_viewers', context.deployment is None):
            active_shares.extend(self.repo_config.shares)

        if active_shares:
            User = get_user_model()
            for share in active_shares:
                user = User.objects.filter(username__iexact=share.username).first()
                if user and user.id != tree.owner_id:
                    role_obj = TreeAccessRole.cached(share.role)
                    TreeAccess.objects.update_or_create(
                        tree=tree,
                        user=user,
                        defaults={
                            'role': role_obj,
                            'can_view_private': share.can_view_private,
                        },
                    )
                    self._write(context, f'Granted {share.role} access on "{tree.name}" to {user.username}')

        # 2. Optional per-tree excluded people
        excluded = job_opts.get('excluded_people') or ()
        if excluded:
            removed = 0
            for given_name, family_name in excluded:
                try:
                    person = tree.find_person(given_name, family_name)
                    person.delete()
                    removed += 1
                except Person.DoesNotExist:
                    continue
            self._write(context, f'Removed {removed} excluded person record(s).')

        # 3. Auto-import XML citations and companion scans
        if context.options.get('skip_citations'):
            self._write(context, 'Skipping citation archive import (--skip-citations).')
            return

        cite_mode = job_opts.get('import_citations', True)
        if cite_mode is False:
            self._write(context, f'Skipping citation archive import for "{tree.name}" (disabled in config).')
            return

        xml_dir, img_dir = self._resolve_citation_dirs(job)
        if xml_dir is None or not xml_dir.is_dir():
            return

        has_xml = any(p.is_file() and p.suffix.lower() == '.xml' for p in xml_dir.iterdir())
        if not has_xml:
            return

        only_matched = bool(job.prune_to_root) or (cite_mode == 'only_matched')
        self._write(
            context,
            f'Importing citations for "{tree.name}" from {xml_dir} (images: {img_dir})...',
        )
        report = import_citation_archive(
            tree=tree,
            xml_dir=xml_dir,
            img_dir=img_dir if (img_dir and img_dir.is_dir()) else xml_dir,
            dry_run=False,
            only_matched=only_matched,
            stdout=context.stdout,
        )
        self._write(
            context,
            f'Citations imported: {report.files_imported}/{report.files_seen} XML files | '
            f'Sources +{report.sources_created} | '
            f'Citations +{report.citations_created}/{report.citations_updated} upd | '
            f'Transcriptions +{report.transcriptions_created} | '
            f'Images +{report.images_added} ({report.images_skipped} skipped) | '
            f'Links: {report.event_links_created} event, {report.person_links_created} person',
        )
        if report.unmatched_files:
            if job.prune_to_root:
                self._write(
                    context,
                    f'Skipped {len(report.unmatched_files)} citation XML(s) belonging to branches outside this pruned subtree.',
                )
            else:
                self._write(context, f'Unmatched citation XMLs ({len(report.unmatched_files)}):')
                for path_str in report.unmatched_files:
                    self._write(context, f'  - {path_str}')
        if report.ambiguous_files:
            self._write(context, f'Ambiguous citation XMLs ({len(report.ambiguous_files)}):')
            for path_str in report.ambiguous_files:
                self._write(context, f'  - {path_str}')

    @staticmethod
    def _write(context: ImportContext, message: str) -> None:
        if context.stdout is not None:
            context.stdout.write(message)
        else:
            print(message)


def validate_data_dir(data_dir: Path) -> tuple[DataRepoConfig, list[Any], list[str]]:
    """Validate `<data_dir>/config.*` and every deployment under `deployments/`.

    Returns `(repo_config, deployments, errors)` where `errors` is empty on success.
    """
    from trees.deployments import _load_deployment_module

    root = Path(data_dir).expanduser().resolve()
    errors: list[str] = []
    deployments: list[Any] = []

    if not root.is_dir():
        return DataRepoConfig(data_dir=root), [], [f'Data directory does not exist: {root}']

    try:
        repo_config = load_data_repo_config(root)
    except ConfigValidationError as ex:
        return DataRepoConfig(data_dir=root), [], [str(ex)]

    deps_root = root / 'deployments'
    if deps_root.is_dir():
        context = ImportContext(data_dir=root)
        for child in sorted(deps_root.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name.startswith('.'):
                continue
            try:
                cfg_file = find_deployment_config_file(child)
            except ConfigValidationError as ex:
                errors.append(str(ex))
                continue
            if cfg_file is None:
                continue

            try:
                if cfg_file.suffix.lower() in DECLARATIVE_EXTENSIONS:
                    specs = [load_deployment_config(cfg_file, data_dir=root, repo_config=repo_config)]
                else:
                    specs = _load_deployment_module(cfg_file, context)
            except (ConfigValidationError, ValueError, ImportError) as ex:
                errors.append(str(ex))
                continue

            for spec in specs:
                deployments.append(spec)
                # Verify referenced paths exist on disk
                for j_idx, job in enumerate(spec.import_jobs):
                    if not job.gedcom_path.is_file():
                        errors.append(
                            f'{spec.slug} -> trees[{j_idx}].gedcom: GEDCOM file not found: {job.gedcom_path}'
                        )
                page_slugs = set()
                for p_idx, page in enumerate(spec.pages):
                    if page.slug in page_slugs:
                        errors.append(f'{spec.slug} -> pages[{p_idx}]: duplicate page slug "{page.slug}"')
                    page_slugs.add(page.slug)
                    if page.page_dir is not None:
                        if not page.page_dir.is_dir():
                            errors.append(
                                f'{spec.slug} -> pages[{p_idx}].dir: directory not found: {page.page_dir}'
                            )
                        elif not (page.page_dir / 'body.html').is_file() and not page.body_html:
                            errors.append(
                                f'{spec.slug} -> pages[{p_idx}].dir: missing body.html in {page.page_dir}'
                            )
                    elif page.html_path is not None and not page.html_path.is_file():
                        errors.append(
                            f'{spec.slug} -> pages[{p_idx}].html_path: file not found: {page.html_path}'
                        )
                if spec.home_page_slug and spec.home_page_slug not in page_slugs:
                    errors.append(
                        f'{spec.slug} -> home_page: page slug "{spec.home_page_slug}" is not declared in pages'
                    )
                for img_idx, img in enumerate(spec.page_images):
                    if not img.image_path.is_file():
                        errors.append(
                            f'{spec.slug} -> page_images[{img_idx}].path: image file not found: {img.image_path}'
                        )

    return repo_config, deployments, errors
