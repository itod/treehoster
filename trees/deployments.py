"""Pure-Python multi-site deployment definitions, discovery, config renderers, and remote push tools.

Enables managing multiple independent TreeHoster sites (e.g., a private full-tree research
site plus one or more public pruned family-line showcase sites) from a single open-source
`treehoster` checkout and a separate private data repository (`TREEHOSTER_DATA_DIR`).
"""

from dataclasses import dataclass, field
import importlib.util
from pathlib import Path
import re
import secrets
import shlex
import sqlite3
import subprocess
import sys
from typing import Any

from django.conf import settings

from trees.importers.base import (
    GedcomImportJob,
    ImportContext,
    MediaDeployConfig,
    MenuItemSpec,
    PageImageSpec,
    PageSpec,
    SiteConfigSpec,
    load_plugins,
    resolve_data_dir,
)


SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,63}$')


def validate_deployment_slug(slug: str) -> str:
    cleaned = (slug or '').strip().lower()
    if not SLUG_RE.match(cleaned):
        raise ValueError(
            f'Invalid deployment slug "{slug}". Use lowercase letters, digits, hyphens, or underscores.'
        )
    return cleaned


@dataclass
class ServerDeployTarget:
    """Remote Linux/Nginx/Gunicorn target parameters for a TreeHoster deployment."""

    host: str
    user: str
    project_dir: str
    ssh_port: int = 22
    ssh_key: str = ''
    code_subdir: str = 'treehoster'
    venv_subdir: str = 'venv'
    static_subdir: str = 'static'
    media_subdir: str = 'media'
    db_name: str = 'trees'
    remote_group: str = 'www-data'
    gunicorn_service: str = 'gunicorn-treehoster'
    gunicorn_socket: str = ''
    ssl_cert_path: str = ''
    ssl_key_path: str = ''
    www_alias: bool = True
    extra_rsync_args: tuple[str, ...] = ()

    def __post_init__(self):
        self.project_dir = self.project_dir.rstrip('/')
        if not self.gunicorn_socket:
            self.gunicorn_socket = f'/run/{self.gunicorn_service}.sock'

    @property
    def code_dir(self) -> str:
        return f'{self.project_dir}/{self.code_subdir}'

    @property
    def venv_dir(self) -> str:
        return f'{self.project_dir}/{self.venv_subdir}'

    @property
    def venv_python(self) -> str:
        return f'{self.venv_dir}/bin/python3'

    @property
    def static_dir(self) -> str:
        return f'{self.project_dir}/{self.static_subdir}'

    @property
    def media_dir(self) -> str:
        return f'{self.project_dir}/{self.media_subdir}'

    @property
    def target_prefix(self) -> str:
        return f'{self.user}@{self.host}' if self.user else self.host

    def ssh_argv(self) -> list[str]:
        argv = ['ssh', '-p', str(self.ssh_port or 22)]
        if self.ssh_key:
            argv.extend(['-i', str(Path(self.ssh_key).expanduser())])
        return argv

    def to_media_deploy_config(self) -> MediaDeployConfig:
        return MediaDeployConfig(
            backend='rsync',
            remote_host=self.host,
            remote_user=self.user,
            remote_media_dir=self.media_dir,
            ssh_port=self.ssh_port,
            ssh_key=self.ssh_key,
            remote_group=self.remote_group,
            extra_rsync_args=self.extra_rsync_args,
        )


@dataclass
class DeploymentSpec:
    """Declarative specification for a single TreeHoster site deployment."""

    slug: str
    domain: str
    title: str
    subtitle: str = ''
    copyright: str = ''
    head_html: str = ''
    contact_name: str = ''
    contact_bio: str = ''
    contact_email: str = ''
    require_login: bool = False
    enable_login: bool = True
    default_basemap: str = 'archival'
    import_jobs: list[GedcomImportJob] = field(default_factory=list)
    pages: list[PageSpec] = field(default_factory=list)
    page_images: list[PageImageSpec] = field(default_factory=list)
    menu_items: list[MenuItemSpec] = field(default_factory=list)
    home_page_slug: str | None = None
    primary_tree_name: str | None = None
    include_citations: bool = True
    include_user_fixtures: bool = True
    fixture_overrides: dict[str, Path] = field(default_factory=dict)
    server: ServerDeployTarget | None = None
    extra_env: dict[str, str] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)
    source_dir: Path | None = None
    config_path: Path | None = None

    def __post_init__(self):
        self.slug = validate_deployment_slug(self.slug)
        self.fixture_overrides = {
            k: Path(v).expanduser() for k, v in (self.fixture_overrides or {}).items()
        }
        if self.source_dir is not None:
            self.source_dir = Path(self.source_dir).expanduser()
        if self.config_path is not None:
            self.config_path = Path(self.config_path).expanduser()

    def to_site_config_spec(self) -> SiteConfigSpec:
        return SiteConfigSpec(
            code=self.slug,
            title=self.title,
            subtitle=self.subtitle,
            copyright=self.copyright,
            head_html=self.head_html,
            primary_tree_name=self.primary_tree_name,
            home_page_slug=self.home_page_slug,
            require_login=self.require_login,
            default_basemap=self.default_basemap,
            contact_name=self.contact_name,
            contact_bio=self.contact_bio,
            contact_email=self.contact_email,
        )


def deployment_build_dir(slug: str) -> Path:
    return Path(settings.BASE_DIR) / '.deployments' / validate_deployment_slug(slug)


def deployment_db_path(slug: str, db_name: str | None = None) -> Path:
    name = db_name or getattr(settings, 'TREES_DB_NAME', 'trees')
    return deployment_build_dir(slug) / f'{name}.sqlite3'


def deployment_media_dir(slug: str) -> Path:
    return deployment_build_dir(slug) / 'media'


def _load_deployment_module(deployment_file: Path, context: ImportContext) -> list[DeploymentSpec]:
    resolved = deployment_file.expanduser().resolve()
    parent_str = str(resolved.parent)
    data_dir_str = str(context.data_dir) if context.data_dir else None
    added: list[str] = []
    for path_str in (parent_str, data_dir_str):
        if path_str and path_str not in sys.path:
            sys.path.insert(0, path_str)
            added.append(path_str)

    module_name = f'treehoster_deployment_{resolved.parent.name}'
    try:
        spec = importlib.util.spec_from_file_location(module_name, str(resolved))
        if spec is None or spec.loader is None:
            raise ImportError(f'Could not load deployment module: {resolved}')
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
    finally:
        for path_str in added:
            if path_str in sys.path:
                sys.path.remove(path_str)

    specs: list[DeploymentSpec] = []
    get_dep = getattr(module, 'get_deployment', None)
    if callable(get_dep):
        res = get_dep(context)
        if isinstance(res, DeploymentSpec):
            specs.append(res)
        elif isinstance(res, (list, tuple)):
            specs.extend(s for s in res if isinstance(s, DeploymentSpec))
    else:
        dep_obj = getattr(module, 'DEPLOYMENT', None)
        if isinstance(dep_obj, DeploymentSpec):
            specs.append(dep_obj)

    for s in specs:
        if s.source_dir is None:
            s.source_dir = resolved.parent
        if s.config_path is None:
            s.config_path = resolved
    return specs


def discover_deployments(
    *,
    data_dir=None,
    plugin_specs=None,
    plugins=None,
    stdout=None,
) -> dict[str, DeploymentSpec]:
    """Discover all configured `DeploymentSpec`s from plugins and `<data_dir>/deployments/*/deployment.{yaml,yml,toml,py}`."""
    from trees.config_loader import (
        DECLARATIVE_EXTENSIONS,
        find_deployment_config_file,
        load_data_repo_config,
        load_deployment_config,
    )

    resolved_data_dir = resolve_data_dir(data_dir)
    active_plugins = (
        list(plugins)
        if plugins is not None
        else load_plugins(data_dir=resolved_data_dir, plugin_specs=plugin_specs)
    )
    context = ImportContext(data_dir=resolved_data_dir, stdout=stdout)

    found: dict[str, DeploymentSpec] = {}

    for plugin in active_plugins:
        for dep in (plugin.get_deployments(context) or []):
            if isinstance(dep, DeploymentSpec):
                found[dep.slug] = dep

    if resolved_data_dir is not None:
        deployments_root = resolved_data_dir / 'deployments'
        if deployments_root.is_dir():
            repo_config = load_data_repo_config(resolved_data_dir)
            for child in sorted(deployments_root.iterdir(), key=lambda p: p.name.lower()):
                if not child.is_dir() or child.name.startswith('.'):
                    continue
                dep_file = find_deployment_config_file(child)
                if dep_file is None:
                    continue
                if dep_file.suffix.lower() in DECLARATIVE_EXTENSIONS:
                    dep = load_deployment_config(
                        dep_file,
                        data_dir=resolved_data_dir,
                        repo_config=repo_config,
                    )
                    found[dep.slug] = dep
                else:
                    for dep in _load_deployment_module(dep_file, context):
                        found[dep.slug] = dep

    return dict(sorted(found.items(), key=lambda kv: kv[0]))


def get_active_deployment(
    slug: str | None = None,
    *,
    data_dir=None,
    plugin_specs=None,
    plugins=None,
    stdout=None,
) -> DeploymentSpec | None:
    """Return the active `DeploymentSpec` (from explicit `slug` or `settings.TREEHOSTER_DEPLOYMENT`)."""
    target_slug = (slug or getattr(settings, 'TREEHOSTER_DEPLOYMENT', '') or '').strip().lower()
    if not target_slug:
        return None
    all_deps = discover_deployments(
        data_dir=data_dir,
        plugin_specs=plugin_specs,
        plugins=plugins,
        stdout=stdout,
    )
    if target_slug not in all_deps:
        available = ', '.join(sorted(all_deps.keys())) or '(none)'
        raise ValueError(
            f'Unknown deployment "{target_slug}". Available deployments: {available}'
        )
    return all_deps[target_slug]


def sync_django_sites_for_deployment(spec: DeploymentSpec, using=None) -> None:
    """Keep django.contrib.sites records aligned with the active deployment's domain & title."""
    from django.contrib.sites.models import Site

    db_alias = using or settings.TREES_DB_LABEL
    Site.objects.using(db_alias).update_or_create(
        id=1,
        defaults={'domain': spec.domain, 'name': spec.title},
    )
    Site.objects.using(db_alias).update_or_create(
        id=3,
        defaults={'domain': 'localhost:8000', 'name': f'DEV: {spec.title}'},
    )


# ---------------------------------------------------------------------------
# Pure-Python Server Config Renderers (Nginx, Gunicorn systemd, Server .env)
# ---------------------------------------------------------------------------

def render_nginx_conf(spec: DeploymentSpec) -> str:
    server = spec.server or ServerDeployTarget(
        host='127.0.0.1',
        user='www-data',
        project_dir=f'/var/www/{spec.domain}',
        gunicorn_service=f'gunicorn-{spec.slug}',
    )
    server_names = [spec.domain]
    if server.www_alias and not spec.domain.startswith('www.'):
        server_names.append(f'www.{spec.domain}')

    ssl_cert = server.ssl_cert_path or f'/etc/letsencrypt/live/{spec.domain}/fullchain.pem'
    ssl_key = server.ssl_key_path or f'/etc/letsencrypt/live/{spec.domain}/privkey.pem'
    names_block = '\n                '.join(server_names)

    redirect_blocks = '\n\n'.join(
        f'    if ($host = {name}) {{\n'
        f'        return 301 https://$host$request_uri;\n'
        f'    }}'
        for name in server_names
    )

    if spec.require_login:
        media_block = f"""    # Private deployment: /media/ requests route through Django auth + X-Accel-Redirect
    location /_protected_media/ {{
        internal;
        alias {server.media_dir}/;
        add_header Cache-Control "private, max-age=86400";
        add_header X-Content-Type-Options "nosniff";
    }}"""
    else:
        media_block = f"""    location /media/ {{
        alias {server.media_dir}/;
        expires 30d;
        add_header Cache-Control "public";
        add_header X-Content-Type-Options "nosniff";
    }}"""

    return f"""# Generated by TreeHoster (`python manage.py render_deploy_configs {spec.slug}`)
server {{
    server_name {names_block}
                ;

    client_max_body_size 25M;

    gzip on;
    gzip_vary on;
    gzip_min_length 1024;
    gzip_types text/plain text/css application/json application/javascript text/xml application/xml image/svg+xml;

    location = /favicon.ico {{
        alias {server.static_dir}/trees/i/icon_16@2x.png;
        access_log off;
        log_not_found off;
        expires 30d;
        add_header Cache-Control "public";
        add_header X-Content-Type-Options "nosniff";
    }}

{media_block}

    location /static/ {{
        root {server.project_dir};
        expires 30d;
        add_header Cache-Control "public";
        add_header X-Content-Type-Options "nosniff";
    }}

    location / {{
        include proxy_params;
        proxy_pass http://unix:{server.gunicorn_socket};
    }}

    listen [::]:443 ssl;
    listen 443 ssl;
    ssl_certificate {ssl_cert};
    ssl_certificate_key {ssl_key};
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;
}}

server {{
{redirect_blocks}

    listen 80;
    listen [::]:80;
    server_name {names_block}
                ;
    return 404;
}}
"""


def render_gunicorn_socket(spec: DeploymentSpec) -> str:
    server = spec.server or ServerDeployTarget(
        host='127.0.0.1',
        user='www-data',
        project_dir=f'/var/www/{spec.domain}',
        gunicorn_service=f'gunicorn-{spec.slug}',
    )
    return f"""# Generated by TreeHoster (`python manage.py render_deploy_configs {spec.slug}`)
[Unit]
Description={spec.title} ({spec.domain}) Gunicorn socket

[Socket]
ListenStream={server.gunicorn_socket}

[Install]
WantedBy=sockets.target
"""


def render_gunicorn_service(spec: DeploymentSpec) -> str:
    server = spec.server or ServerDeployTarget(
        host='127.0.0.1',
        user='www-data',
        project_dir=f'/var/www/{spec.domain}',
        gunicorn_service=f'gunicorn-{spec.slug}',
    )
    return f"""# Generated by TreeHoster (`python manage.py render_deploy_configs {spec.slug}`)
[Unit]
Description={spec.title} ({spec.domain}) Gunicorn daemon
Requires={server.gunicorn_service}.socket
After=network.target

[Service]
User={server.user}
Group={server.remote_group}
WorkingDirectory={server.code_dir}
ExecStart={server.venv_dir}/bin/gunicorn \\
          --access-logfile - \\
          --workers 3 \\
          --bind unix:{server.gunicorn_socket} \\
          treehoster.wsgi:application

[Install]
WantedBy=multi-user.target
"""


def render_server_env(spec: DeploymentSpec, *, secret_key: str | None = None) -> str:
    server = spec.server or ServerDeployTarget(
        host='127.0.0.1',
        user='appuser',
        project_dir=f'/var/www/{spec.domain}',
        gunicorn_service=f'gunicorn-{spec.slug}',
    )
    resolved_secret = secret_key or secrets.token_urlsafe(50)
    lines = [
        f'# Production .env for {spec.title} ({spec.domain})',
        f'# Generated by TreeHoster (`python manage.py render_deploy_configs {spec.slug}`)',
        '',
        f'SERVER_IP="{server.host}"',
        f'DOMAIN_NAME="{spec.domain}"',
        'SITE_ID=1',
        'PRODUCTION=1',
        'ON_SERVER=1',
        'DJANGO_DEBUG=0',
        f'DJANGO_SECRET_KEY="{resolved_secret}"',
        'SHOW_DEBUG_TOOLBAR=0',
        f'ENABLE_LOGIN={1 if spec.enable_login else 0}',
        f'REQUIRE_LOGIN={1 if spec.require_login else 0}',
        'HTML_MINIFY=0',
        '',
        f'USER_NAME="{server.user}"',
        f'USER_GROUP="{server.remote_group}"',
        f'STATIC_DIR="{server.static_dir}"',
        f'MEDIA_DIR="{server.media_dir}"',
        'IMPORT_DIR=""',
        'TREEHOSTER_DATA_DIR=""',
        'TREEHOSTER_IMPORTER=""',
        f'TREEHOSTER_DEPLOYMENT="{spec.slug}"',
        'CITATIONS_XML_DIR=""',
        'CITATIONS_IMG_DIR=""',
        'MEDIA_DEPLOY_BACKEND="rsync"',
        f'MEDIA_DEPLOY_SSH_PORT={server.ssh_port}',
        f'MEDIA_DEPLOY_SSH_KEY="{server.ssh_key}"',
        '',
        'TREES_USE_POSTGRES=0',
        'TREES_DB_HOST="localhost"',
        'TREES_DB_PORT="5432"',
        f'TREES_DB_NAME="{server.db_name}"',
        'TREES_DB_USERNAME="treehoster"',
        'TREES_DB_PASSWORD=""',
        '',
        'ENABLE_DEFAULT_CACHE=0',
        'ENABLE_DOMAIN_ENUM_CACHE=0',
        'ENABLE_ENTITY_CACHE=0',
        f'CACHE_DIR="/var/tmp/treehoster_cache_{spec.slug}"',
        f'CACHE_KEY_PREFIX="treehoster_{spec.slug}"',
        '',
        'EMAIL_HOST="smtp.example.com"',
        'EMAIL_PORT=587',
        'EMAIL_HOST_USER=""',
        'EMAIL_HOST_PASSWORD=""',
        f'DEFAULT_FROM_EMAIL="noreply@{spec.domain}"',
        f'ADMIN_NAME="{spec.title} Admin"',
        f'ADMIN_EMAIL="admin@{spec.domain}"',
    ]
    if spec.extra_env:
        lines.append('')
        lines.append('# Extra deployment-specific environment variables')
        for k, v in spec.extra_env.items():
            lines.append(f'{k}="{v}"')
    return '\n'.join(lines) + '\n'


def write_deployment_configs(
    spec: DeploymentSpec,
    output_dir: Path,
    *,
    force_env: bool = False,
) -> dict[str, Path]:
    """Write Nginx, Gunicorn socket/service, and `.env.production` files into `output_dir`."""
    out = Path(output_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    service_name = spec.server.gunicorn_service if spec.server else f'gunicorn-{spec.slug}'

    written: dict[str, Path] = {}

    nginx_path = out / f'{spec.domain}.conf'
    nginx_path.write_text(render_nginx_conf(spec), encoding='utf-8')
    written['nginx'] = nginx_path

    socket_path = out / f'{service_name}.socket'
    socket_path.write_text(render_gunicorn_socket(spec), encoding='utf-8')
    written['gunicorn_socket'] = socket_path

    service_path = out / f'{service_name}.service'
    service_path.write_text(render_gunicorn_service(spec), encoding='utf-8')
    written['gunicorn_service'] = service_path

    env_path = out / '.env.production'
    if force_env or not env_path.exists():
        env_path.write_text(render_server_env(spec), encoding='utf-8')
        written['env'] = env_path
    else:
        written['env_skipped'] = env_path

    return written


# ---------------------------------------------------------------------------
# Pure-Python Deployment Scaffolding (`init_deployment`)
# ---------------------------------------------------------------------------

def scaffold_deployment(
    data_dir: Path,
    *,
    slug: str,
    domain: str,
    title: str,
    require_login: bool = False,
    root_name: str = '',
    root_scope: str = 'all',
    prune_to_root: bool = False,
    owner_username: str = 'admin',
    gedcom_relpath: str = 'tree.ged',
    include_pages: bool = True,
    config_format: str = 'yaml',
    force: bool = False,
) -> Path:
    """Create a starter `<data_dir>/deployments/<slug>/` directory with `deployment.{yaml,toml,py}` and starter pages."""
    fmt = (config_format or 'yaml').strip().lower()
    if fmt not in ('yaml', 'toml', 'py'):
        raise ValueError(f'Invalid config_format "{config_format}". Use yaml, toml, or py.')

    clean_slug = validate_deployment_slug(slug)
    data_root = Path(data_dir).expanduser()
    dep_dir = data_root / 'deployments' / clean_slug
    ext = 'yaml' if fmt == 'yaml' else ('toml' if fmt == 'toml' else 'py')
    dep_file = dep_dir / f'deployment.{ext}'

    if not force:
        for existing_name in ('deployment.yaml', 'deployment.yml', 'deployment.toml', 'deployment.py'):
            existing = dep_dir / existing_name
            if existing.exists():
                raise FileExistsError(f'Deployment already exists: {existing} (pass --force to overwrite)')

    dep_dir.mkdir(parents=True, exist_ok=True)

    # Scaffold starter pages if requested
    if include_pages:
        pages_dir = dep_dir / 'pages'
        home_dir = pages_dir / 'home'
        about_dir = pages_dir / 'about'
        for pdir in (home_dir, about_dir):
            (pdir / 'images').mkdir(parents=True, exist_ok=True)
            (pdir / 'images' / '.gitkeep').write_text('', encoding='utf-8')

        home_html = home_dir / 'body.html'
        if force or not home_html.exists():
            home_html.write_text(
                f'<p class="lead">Welcome to <strong>{title}</strong>.</p>\n'
                f'<p>Explore our <a href="[[fan]]">Interactive Fan Chart</a>, '
                f'<a href="[[search]]">Search the Tree</a>, or browse '
                f'<a href="[[pages]]">Family Stories</a>.</p>\n',
                encoding='utf-8',
            )

        about_html = about_dir / 'body.html'
        if force or not about_html.exists():
            about_html.write_text(
                f'<h2>About {title}</h2>\n'
                f'<p>Add background history, research notes, and links to ancestors using '
                f'<code>[[person:First Last 1870]]</code> or <code>[[image:photo.jpg]]</code>.</p>\n',
                encoding='utf-8',
            )

        about_preview = about_dir / 'preview.html'
        if force or not about_preview.exists():
            about_preview.write_text(
                f'<p>Background history and research notes for {title}.</p>\n',
                encoding='utf-8',
            )

    vis_str = 'private' if require_login else 'public'

    if fmt == 'yaml':
        safe_title = title.replace('"', '\\"')
        safe_gedcom = gedcom_relpath.replace('"', '\\"')
        safe_owner = owner_username.replace('"', '\\"')
        root_yaml = f'"{root_name.replace(chr(34), chr(92) + chr(34))}"' if root_name else 'null'
        home_yaml = 'home' if include_pages else 'null'
        pages_yaml = (
            f'''pages:
  - slug: home
    title: "Welcome to {safe_title}"
    short_title: Home
    visibility: public
    sort_order: 10
  - slug: about
    title: "About {safe_title}"
    short_title: About
    summary: "Background history and research notes."
    visibility: public
    show_in_footer: true
    sort_order: 20

menu:
  - label: Tree
    preset: tree
    sort_order: 5
  - label: Visualizations
    preset: visualizations
    sort_order: 10
  - label: Stories
    sort_order: 50
    children:
      - label: About
        page: about
        sort_order: 10
      - label: All Stories
        type: page_index
        sort_order: 20
  - label: Contact
    type: contact
    sort_order: 60'''
            if include_pages
            else 'pages: []\nmenu: []'
        )
        dep_text = f'''# TreeHoster deployment configuration for {domain} ({title})
slug: {clean_slug}
domain: {domain}
title: "{safe_title}"
subtitle: ""
copyright: ""
contact:
  name: ""
  bio: ""
  email: ""
require_login: {"true" if require_login else "false"}
enable_login: true
default_basemap: archival
home_page: {home_yaml}
include_citations: true
include_user_fixtures: true

trees:
  - gedcom: "{safe_gedcom}"
    owner: "{safe_owner}"
    name: "{safe_title}"
    slug: {clean_slug}
    visibility: {vis_str}
    root_person: {root_yaml}
    me_person: null
    root_scope: {root_scope}
    prune_to_root: {"true" if prune_to_root else "false"}

{pages_yaml}

server:
  host: 127.0.0.1
  user: deploy
  project_dir: /var/www/{domain}
  remote_group: www-data
  gunicorn_service: gunicorn-{clean_slug}
'''
        dep_file.write_text(dep_text, encoding='utf-8')
        return dep_dir

    if fmt == 'toml':
        safe_title = title.replace('"', '\\"')
        safe_gedcom = gedcom_relpath.replace('"', '\\"')
        safe_owner = owner_username.replace('"', '\\"')
        root_toml = f'root_person = "{root_name.replace(chr(34), chr(92) + chr(34))}"\n' if root_name else ''
        home_toml = 'home_page = "home"\n' if include_pages else ''
        pages_toml = (
            f'''[[pages]]
slug = "home"
title = "Welcome to {safe_title}"
short_title = "Home"
visibility = "public"
sort_order = 10

[[pages]]
slug = "about"
title = "About {safe_title}"
short_title = "About"
summary = "Background history and research notes."
visibility = "public"
show_in_footer = true
sort_order = 20

[[menu]]
label = "Tree"
preset = "tree"
sort_order = 5

[[menu]]
label = "Visualizations"
preset = "visualizations"
sort_order = 10

[[menu]]
label = "Stories"
sort_order = 50

  [[menu.children]]
  label = "About"
  page = "about"
  sort_order = 10

  [[menu.children]]
  label = "All Stories"
  type = "page_index"
  sort_order = 20

[[menu]]
label = "Contact"
type = "contact"
sort_order = 60'''
            if include_pages
            else ''
        )
        dep_text = f'''# TreeHoster deployment configuration for {domain} ({title})
slug = "{clean_slug}"
domain = "{domain}"
title = "{safe_title}"
subtitle = ""
copyright = ""
require_login = {"true" if require_login else "false"}
enable_login = true
default_basemap = "archival"
{home_toml}include_citations = true
include_user_fixtures = true

[contact]
name = ""
bio = ""
email = ""

[[trees]]
gedcom = "{safe_gedcom}"
owner = "{safe_owner}"
name = "{safe_title}"
slug = "{clean_slug}"
visibility = "{vis_str}"
{root_toml}root_scope = "{root_scope}"
prune_to_root = {"true" if prune_to_root else "false"}

{pages_toml}

[server]
host = "127.0.0.1"
user = "deploy"
project_dir = "/var/www/{domain}"
remote_group = "www-data"
gunicorn_service = "gunicorn-{clean_slug}"
'''
        dep_file.write_text(dep_text, encoding='utf-8')
        return dep_dir

    # Python power-user scaffold (`--format py`)
    pages_block = '[]'
    menu_block = '[]'
    home_slug_expr = 'None'
    if include_pages:
        home_slug_expr = "'home'"
        pages_block = """[
        PageSpec(
            slug='home',
            title='Welcome to """ + title.replace("'", "\\'") + """',
            short_title='Home',
            page_dir=PAGES_DIR / 'home',
            visibility=Visibility.PUBLIC,
            sort_order=10,
        ),
        PageSpec(
            slug='about',
            title='About """ + title.replace("'", "\\'") + """',
            short_title='About',
            summary='Background history and research notes.',
            page_dir=PAGES_DIR / 'about',
            visibility=Visibility.PUBLIC,
            show_in_footer=True,
            sort_order=20,
        ),
    ]"""
        menu_block = """[
        MenuItemSpec(
            label='Tree',
            target_type='dropdown',
            sort_order=5,
            children=(
                MenuItemSpec(label='Info', target_type='tree', sort_order=10),
                MenuItemSpec(label='People', target_type='people', sort_order=20),
                MenuItemSpec(label='Tags', target_type='tags', sort_order=30),
                MenuItemSpec(label='Places', target_type='places', sort_order=40),
                MenuItemSpec(label='Citations', target_type='citations', sort_order=50),
                MenuItemSpec(label='Sources', target_type='sources', sort_order=60),
            ),
        ),
        MenuItemSpec(
            label='Visualizations',
            target_type='dropdown',
            sort_order=10,
            children=(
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
            ),
        ),
        MenuItemSpec(
            label='Stories',
            target_type='dropdown',
            sort_order=50,
            children=(
                MenuItemSpec(label='About', target_type='page', page_slug='about', sort_order=10),
                MenuItemSpec(label='All Stories', target_type='page_index', sort_order=20),
            ),
        ),
        MenuItemSpec(label='Contact', target_type='contact', sort_order=60),
    ]"""

    root_spec_expr = repr(root_name) if root_name else 'None'
    vis_expr = 'Visibility.PRIVATE' if require_login else 'Visibility.PUBLIC'

    dep_code = f'''"""TreeHoster deployment specification for {domain} ({title})."""

from pathlib import Path

from trees.deployments import DeploymentSpec, ServerDeployTarget
from trees.importers.base import GedcomImportJob, MenuItemSpec, PageImageSpec, PageSpec
from trees.models import RootScope, Visibility


DEPLOYMENT_DIR = Path(__file__).resolve().parent
DATA_DIR = DEPLOYMENT_DIR.parent.parent
PAGES_DIR = DEPLOYMENT_DIR / 'pages'
GEDCOM_PATH = DATA_DIR / {gedcom_relpath!r}


DEPLOYMENT = DeploymentSpec(
    slug={clean_slug!r},
    domain={domain!r},
    title={title!r},
    subtitle='',
    copyright='',
    require_login={require_login!r},
    enable_login=True,
    home_page_slug={home_slug_expr},
    include_citations=True,
    include_user_fixtures=True,
    import_jobs=[
        GedcomImportJob(
            gedcom_path=GEDCOM_PATH,
            owner_username={owner_username!r},
            tree_name={title!r},
            visibility={vis_expr},
            root_person_spec={root_spec_expr},
            me_person_spec=None,
            root_scope={root_scope!r},
            prune_to_root={prune_to_root!r},
        ),
    ],
    pages={pages_block},
    page_images=[],
    menu_items={menu_block},
    server=ServerDeployTarget(
        host='127.0.0.1',
        user='deploy',
        project_dir='/var/www/{domain}',
        remote_group='www-data',
        gunicorn_service='gunicorn-{clean_slug}',
    ),
)
'''
    dep_file.write_text(dep_code, encoding='utf-8')
    return dep_dir


# ---------------------------------------------------------------------------
# Pure-Python Remote Push Helper (`push_deployment`)
# ---------------------------------------------------------------------------

def get_sqlite_referenced_media_paths(db_path: Path) -> list[str]:
    """Read all CitationImage and PageImage relative paths directly from a built SQLite DB."""
    if not db_path.is_file():
        return []
    paths: set[str] = set()
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        for table in ('trees_citation_image', 'trees_page_image'):
            exists = cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not exists:
                continue
            for (img_name,) in cur.execute(f'SELECT image FROM {table}'):
                if img_name:
                    normalized = str(img_name).replace('\\', '/').lstrip('/')
                    if normalized:
                        paths.add(normalized)
    finally:
        conn.close()
    return sorted(paths)


def _emit(stdout: Any, msg: str) -> None:
    if stdout is not None:
        stdout.write(msg)
    else:
        print(msg)


def push_deployment_remote(
    spec: DeploymentSpec,
    *,
    push_db: bool = True,
    push_media: bool = True,
    collect_static: bool = True,
    clear_cache: bool = True,
    restart: bool = True,
    dry_run: bool = False,
    db_path: Path | None = None,
    media_root: Path | None = None,
    relative_media_paths: list[str] | None = None,
    stdout: Any = None,
) -> dict[str, Any]:
    """Push a locally built deployment (SQLite DB + DB-referenced media) to its remote server."""
    from trees.importers.media import deploy_media_rsync

    if spec.server is None:
        raise ValueError(f'Deployment "{spec.slug}" has no ServerDeployTarget configured.')

    server = spec.server
    local_db = Path(db_path) if db_path is not None else deployment_db_path(spec.slug, db_name=server.db_name)
    local_media = Path(media_root) if media_root is not None else deployment_media_dir(spec.slug)

    if push_db and not local_db.is_file():
        raise FileNotFoundError(
            f'Built SQLite DB not found at {local_db}. Run `python manage.py build_deployment {spec.slug}` first.'
        )

    ssh_argv = server.ssh_argv()
    ssh_cmd_str = ' '.join(shlex.quote(p) for p in ssh_argv)
    summary: dict[str, Any] = {
        'slug': spec.slug,
        'remote_target': f'{server.target_prefix}:{server.project_dir}',
        'dry_run': dry_run,
        'db_pushed': False,
        'media_deployed': 0,
        'missing_media': [],
        'restarted': False,
    }

    # 1. Push SQLite database safely (stage as <db_name>new.sqlite3, backup, swap, chgrp, chmod 660)
    if push_db:
        staged_remote = f'{server.code_dir}/{server.db_name}new.sqlite3'
        live_remote = f'{server.code_dir}/{server.db_name}.sqlite3'
        bak_remote = f'{server.code_dir}/{server.db_name}.sqlite3.bak'

        db_rsync = ['rsync', '-avz']
        if dry_run:
            db_rsync.append('--dry-run')
        db_rsync.extend([
            '-e', ssh_cmd_str,
            str(local_db.resolve()),
            f'{server.target_prefix}:{staged_remote}',
        ])
        _emit(stdout, f'[DB] Running: {" ".join(shlex.quote(c) for c in db_rsync)}')
        subprocess.run(db_rsync, check=True)

        swap_parts = [
            f'if [ -f {shlex.quote(live_remote)} ]; then cp -p {shlex.quote(live_remote)} {shlex.quote(bak_remote)}; fi',
            f'cp -p {shlex.quote(staged_remote)} {shlex.quote(live_remote)}',
        ]
        if server.remote_group:
            swap_parts.append(f'chgrp {shlex.quote(server.remote_group)} {shlex.quote(live_remote)}')
        swap_parts.append(f'chmod 660 {shlex.quote(live_remote)}')
        swap_script = ' && '.join(swap_parts)

        swap_cmd = [*ssh_argv, server.target_prefix, swap_script]
        _emit(stdout, f'[DB swap] {"(dry-run) " if dry_run else ""}{swap_script}')
        if not dry_run:
            subprocess.run(swap_cmd, check=True)
        summary['db_pushed'] = True

    # 2. Push DB-referenced media (CitationImage + PageImage) to remote media_dir
    if push_media:
        rel_paths = (
            list(relative_media_paths)
            if relative_media_paths is not None
            else get_sqlite_referenced_media_paths(local_db)
        )
        if rel_paths:
            if not local_media.is_dir():
                raise FileNotFoundError(f'Local deployment media dir not found: {local_media}')
            media_report = deploy_media_rsync(
                local_media,
                server.to_media_deploy_config(),
                relative_paths=rel_paths,
                dry_run=dry_run,
                stdout=stdout,
            )
            summary['media_deployed'] = media_report.files_deployed
            summary['missing_media'] = list(media_report.missing_db_files)
        else:
            _emit(stdout, f'[Media] No DB-referenced media files for "{spec.slug}"; skipping media rsync.')

    # 3. Remote collectstatic, clear_cache, and Gunicorn restart
    remote_cmds: list[str] = []
    manage_py = f'{server.code_dir}/manage.py'
    if collect_static:
        remote_cmds.append(f'{shlex.quote(server.venv_python)} {shlex.quote(manage_py)} collectstatic --noinput')
    if clear_cache:
        remote_cmds.append(f'{shlex.quote(server.venv_python)} {shlex.quote(manage_py)} clear_cache')
    if restart and server.gunicorn_service:
        remote_cmds.append(f'sudo systemctl restart {shlex.quote(server.gunicorn_service)}')

    if remote_cmds:
        post_script = ' && '.join(remote_cmds)
        needs_tty = bool(restart and server.gunicorn_service)
        post_ssh_argv = ['ssh', '-t', *ssh_argv[1:]] if needs_tty else ssh_argv
        post_cmd = [*post_ssh_argv, server.target_prefix, post_script]
        _emit(stdout, f'[Post-deploy] {"(dry-run) " if dry_run else ""}{post_script}')
        if not dry_run:
            subprocess.run(post_cmd, check=True)
        summary['restarted'] = bool(restart and server.gunicorn_service)

    return summary
