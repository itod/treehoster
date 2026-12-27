"""Pure-Python media collection, integrity verification, and remote deployment engine.

Works both for local / on-server `collectstatic`-style media sync into `settings.MEDIA_ROOT`
and one-command remote push over SSH/rsync (or custom `ImportPlugin.deploy_media()` backends
such as S3, Cloudflare R2, Backblaze B2, or GCS).
"""

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
from typing import Any

from django.conf import settings

from trees.importers.base import (
    DEFAULT_MEDIA_EXTENSIONS,
    ImportContext,
    ImportPlugin,
    MediaDeployConfig,
    MediaSource,
    load_plugins,
    resolve_data_dir,
)


@dataclass
class MediaDeployReport:
    """Summary returned by local media collection and/or remote deployment."""

    mode: str = 'local'
    media_root: Path = field(default_factory=lambda: Path(settings.MEDIA_ROOT))
    remote_target: str = ''
    dry_run: bool = False
    referenced_only: bool = True
    files_scanned: int = 0
    files_copied: int = 0
    files_unchanged: int = 0
    files_deleted: int = 0
    files_deployed: int = 0
    missing_db_files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _emit(stdout: Any, message: str) -> None:
    if stdout is not None:
        stdout.write(message)
    else:
        print(message)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fp:
        for chunk in iter(lambda: fp.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _files_identical(src: Path, dst: Path) -> bool:
    if not dst.is_file():
        return False
    if src.stat().st_size != dst.stat().st_size:
        return False
    return _sha256_file(src) == _sha256_file(dst)


def get_referenced_media_paths() -> list[str]:
    """Return sorted POSIX relative paths (under MEDIA_ROOT) referenced by DB records."""
    from trees.models import CitationImage, PageImage

    paths = set()
    for model_cls in (CitationImage, PageImage):
        for name in model_cls.objects.exclude(image='').exclude(image__isnull=True).values_list('image', flat=True):
            normalized = str(name).replace('\\', '/').lstrip('/')
            if normalized:
                paths.add(normalized)
    return sorted(paths)


def verify_media_integrity(media_root: Path | None = None) -> list[str]:
    """Return any DB-referenced relative media paths that are missing from `media_root`."""
    root = Path(media_root or settings.MEDIA_ROOT)
    missing = []
    for rel_path in get_referenced_media_paths():
        if not (root / rel_path).is_file():
            missing.append(rel_path)
    return missing


def _iter_source_files(source: MediaSource):
    if not source.source_dir.is_dir():
        return
    iterator = source.source_dir.rglob('*') if source.recursive else source.source_dir.iterdir()
    for entry in sorted(iterator, key=lambda p: p.as_posix().lower()):
        if not entry.is_file():
            continue
        if source.extensions and entry.suffix.lower() not in source.extensions:
            continue
        rel_in_src = entry.relative_to(source.source_dir).as_posix()
        rel_in_media = f'{source.media_subdir}/{rel_in_src}' if source.media_subdir else rel_in_src
        yield rel_in_media, entry


def collect_media_to_local(
    sources: list[MediaSource],
    media_root: Path | None = None,
    *,
    referenced_only: bool = True,
    delete_extra: bool = False,
    dry_run: bool = False,
    stdout: Any = None,
) -> MediaDeployReport:
    """Idempotently sync media files from declared `MediaSource`s into `media_root`."""
    root = Path(media_root or settings.MEDIA_ROOT)
    report = MediaDeployReport(
        mode='local',
        media_root=root,
        dry_run=dry_run,
        referenced_only=referenced_only,
    )

    referenced_set = set(get_referenced_media_paths()) if referenced_only else None
    expected_by_subdir: dict[str, set[str]] = {}

    for source in sources:
        if not source.source_dir.is_dir():
            report.warnings.append(f'Media source directory not found: {source.source_dir}')
            continue
        subdir_bucket = expected_by_subdir.setdefault(source.media_subdir, set())

        for rel_path, src_path in _iter_source_files(source):
            if referenced_set is not None and rel_path not in referenced_set:
                continue
            report.files_scanned += 1
            subdir_bucket.add(rel_path)
            dst_path = root / rel_path

            if _files_identical(src_path, dst_path):
                report.files_unchanged += 1
                continue

            if not dry_run:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_path, dst_path)
            report.files_copied += 1

    if delete_extra:
        for subdir, expected_paths in expected_by_subdir.items():
            target_dir = (root / subdir) if subdir else root
            if not target_dir.is_dir():
                continue
            for existing in sorted(target_dir.rglob('*')):
                if not existing.is_file():
                    continue
                rel = existing.relative_to(root).as_posix()
                if rel not in expected_paths:
                    if not dry_run:
                        existing.unlink()
                    report.files_deleted += 1

    report.missing_db_files = verify_media_integrity(root) if not dry_run else []
    return report


def build_rsync_command(
    media_root: Path,
    config: MediaDeployConfig,
    *,
    files_from_path: Path | None = None,
    delete_extra: bool = False,
    dry_run: bool = False,
) -> tuple[list[str], list[str], str]:
    """Build macOS `openrsync` and GNU `rsync` compatible argv + ssh command list."""
    if not config.remote_host or not config.remote_media_dir:
        raise ValueError(
            'Remote media deployment requires remote_host and remote_media_dir '
            '(configure via ImportPlugin.get_media_deploy_config(), .env, or --host/--remote-dir).'
        )

    remote_dir = config.remote_media_dir.rstrip('/')
    target_prefix = f'{config.remote_user}@{config.remote_host}' if config.remote_user else config.remote_host

    ssh_argv = ['ssh', '-p', str(config.ssh_port or 22)]
    if config.ssh_key:
        ssh_argv.extend(['-i', str(Path(config.ssh_key).expanduser())])
    ssh_cmd_str = ' '.join(shlex.quote(part) for part in ssh_argv)

    cmd = ['rsync', '-avz']
    if config.chmod:
        cmd.append(f'--chmod={config.chmod}')
    if dry_run:
        cmd.append('--dry-run')
    else:
        cmd.append(f'--rsync-path=mkdir -p {shlex.quote(remote_dir)} && rsync')
    cmd.extend(['-e', ssh_cmd_str])

    if files_from_path is not None:
        cmd.append(f'--files-from={files_from_path}')
    elif delete_extra:
        cmd.append('--delete')

    if config.extra_rsync_args:
        cmd.extend(config.extra_rsync_args)

    src_arg = f'{Path(media_root).resolve()}/'
    dst_arg = f'{target_prefix}:{remote_dir}/'
    cmd.extend([src_arg, dst_arg])

    return cmd, ssh_argv, target_prefix


def deploy_media_rsync(
    media_root: Path,
    config: MediaDeployConfig,
    *,
    relative_paths: list[str] | None = None,
    delete_extra: bool = False,
    dry_run: bool = False,
    stdout: Any = None,
) -> MediaDeployReport:
    """Push `media_root` (or specific `relative_paths`) to a remote server using rsync over SSH."""
    root = Path(media_root).resolve()
    remote_dir = config.remote_media_dir.rstrip('/')
    target_prefix = f'{config.remote_user}@{config.remote_host}' if config.remote_user else config.remote_host
    report = MediaDeployReport(
        mode='remote:rsync',
        media_root=root,
        remote_target=f'{target_prefix}:{remote_dir}',
        dry_run=dry_run,
        referenced_only=relative_paths is not None,
    )

    if not root.is_dir():
        raise FileNotFoundError(f'Local MEDIA_ROOT does not exist: {root}')

    manifest_path: Path | None = None
    try:
        if relative_paths is not None:
            present = []
            for rel in relative_paths:
                if (root / rel).is_file():
                    present.append(rel)
                else:
                    report.missing_db_files.append(rel)
            report.files_deployed = len(present)
            if not present:
                report.warnings.append('No local media files matched DB references; skipping rsync.')
                return report
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', prefix='treehoster_media_', suffix='.txt', delete=False) as tf:
                tf.write('\n'.join(present) + '\n')
                manifest_path = Path(tf.name)
        else:
            report.files_deployed = sum(1 for p in root.rglob('*') if p.is_file())

        cmd, ssh_argv, _ = build_rsync_command(
            root,
            config,
            files_from_path=manifest_path,
            delete_extra=delete_extra,
            dry_run=dry_run,
        )
        _emit(stdout, f'Running: {" ".join(shlex.quote(c) for c in cmd)}')
        subprocess.run(cmd, check=True)

        if config.remote_group and not dry_run:
            chgrp_cmd = [
                *ssh_argv,
                target_prefix,
                f'chgrp -R {shlex.quote(config.remote_group)} {shlex.quote(remote_dir)}',
            ]
            res = subprocess.run(chgrp_cmd, check=False, capture_output=True, text=True)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout or '').strip()
                report.warnings.append(
                    f'Remote chgrp -R {config.remote_group} exited {res.returncode} '
                    f'(files remain Nginx-readable via chmod): {detail}'
                )
    finally:
        if manifest_path is not None and manifest_path.exists():
            manifest_path.unlink()

    return report


def resolve_media_sources(
    *,
    plugins: list[ImportPlugin],
    context: ImportContext,
    source_dir: str | Path | None = None,
    media_subdir: str = 'citations',
) -> list[MediaSource]:
    """Resolve `MediaSource` list from CLI override, plugins, or `.env` / data-dir defaults."""
    if source_dir:
        return [
            MediaSource(
                source_dir=Path(source_dir),
                media_subdir=media_subdir,
                extensions=DEFAULT_MEDIA_EXTENSIONS,
            )
        ]

    sources: list[MediaSource] = []
    for plugin in plugins:
        sources.extend(plugin.get_media_sources(context) or [])

    if context.deployment is not None and getattr(context.deployment, 'source_dir', None):
        dep_images = Path(context.deployment.source_dir) / 'pages' / 'images'
        if dep_images.is_dir():
            sources.append(MediaSource(source_dir=dep_images, media_subdir='pages'))

    if sources:
        return sources

    explicit_img_dir = getattr(settings, 'CITATIONS_IMG_DIR', '') or ''
    if explicit_img_dir:
        return [MediaSource(source_dir=Path(explicit_img_dir), media_subdir='citations')]

    if context.data_dir is not None:
        fallback_sources = []
        citations_root = context.data_dir / 'citations'
        citations_dir = citations_root / 'jpg'
        if citations_dir.is_dir():
            fallback_sources.append(MediaSource(source_dir=citations_dir, media_subdir='citations'))
        elif citations_root.is_dir():
            for child in sorted(citations_root.iterdir(), key=lambda p: p.name.lower()):
                sub_jpg = child / 'jpg'
                if child.is_dir() and sub_jpg.is_dir():
                    fallback_sources.append(MediaSource(source_dir=sub_jpg, media_subdir='citations'))
        pages_dir = context.data_dir / 'pages' / 'images'
        if pages_dir.is_dir():
            fallback_sources.append(MediaSource(source_dir=pages_dir, media_subdir='pages'))
        if fallback_sources:
            return fallback_sources

    return []


def resolve_media_deploy_config(
    *,
    plugins: list[ImportPlugin],
    context: ImportContext,
    host: str | None = None,
    user: str | None = None,
    remote_dir: str | None = None,
    ssh_port: int | None = None,
    ssh_key: str | None = None,
    remote_group: str | None = None,
) -> MediaDeployConfig:
    """Resolve `MediaDeployConfig` from `.env` defaults, plugin hook, and CLI overrides."""
    config = MediaDeployConfig(
        backend=getattr(settings, 'MEDIA_DEPLOY_BACKEND', 'rsync') or 'rsync',
        remote_host=getattr(settings, 'SERVER_IP', '') or '',
        remote_user=getattr(settings, 'USER_NAME', '') or '',
        remote_media_dir=getattr(settings, 'MEDIA_DIR', '') or '',
        ssh_port=int(getattr(settings, 'MEDIA_DEPLOY_SSH_PORT', 22) or 22),
        ssh_key=getattr(settings, 'MEDIA_DEPLOY_SSH_KEY', '') or '',
        remote_group=getattr(settings, 'USER_GROUP', '') or '',
    )

    for plugin in plugins:
        plugin_cfg = plugin.get_media_deploy_config(context)
        if plugin_cfg is not None:
            config = plugin_cfg

    if context.deployment is not None and getattr(context.deployment, 'server', None) is not None:
        config = context.deployment.server.to_media_deploy_config()

    if host:
        config.remote_host = host
    if user:
        config.remote_user = user
    if remote_dir:
        config.remote_media_dir = remote_dir
    if ssh_port is not None:
        config.ssh_port = int(ssh_port)
    if ssh_key:
        config.ssh_key = ssh_key
    if remote_group is not None:
        config.remote_group = remote_group

    return config


def run_media_deploy(
    *,
    plugins: list[ImportPlugin] | None = None,
    data_dir=None,
    plugin_specs=None,
    media_root: Path | None = None,
    source_dir: str | Path | None = None,
    media_subdir: str = 'citations',
    referenced_only: bool = True,
    collect: bool = True,
    remote: bool = False,
    delete_extra: bool = False,
    dry_run: bool = False,
    host: str | None = None,
    user: str | None = None,
    remote_dir: str | None = None,
    ssh_port: int | None = None,
    ssh_key: str | None = None,
    remote_group: str | None = None,
    options: dict | None = None,
    stdout: Any = None,
) -> MediaDeployReport:
    """Run local media collection and (when `remote=True`) remote deployment via plugin or rsync."""
    from trees.deployments import get_active_deployment

    resolved_data_dir = resolve_data_dir(data_dir)
    active_plugins = (
        list(plugins)
        if plugins is not None
        else load_plugins(data_dir=resolved_data_dir, plugin_specs=plugin_specs)
    )
    active_deployment = get_active_deployment(
        data_dir=resolved_data_dir,
        plugin_specs=plugin_specs,
        plugins=active_plugins,
        stdout=stdout,
    )
    opts = dict(options or {})
    opts.update({
        'referenced_only': referenced_only,
        'remote': remote,
        'delete_extra': delete_extra,
        'dry_run': dry_run,
    })
    context = ImportContext(
        data_dir=resolved_data_dir,
        options=opts,
        stdout=stdout,
        deployment=active_deployment,
    )
    root = Path(media_root or settings.MEDIA_ROOT)

    collect_report: MediaDeployReport | None = None
    if collect:
        sources = resolve_media_sources(
            plugins=active_plugins,
            context=context,
            source_dir=source_dir,
            media_subdir=media_subdir,
        )
        if not sources:
            raise ValueError(
                'No media sources configured. Pass --source-dir, implement '
                'ImportPlugin.get_media_sources(), or set CITATIONS_IMG_DIR / TREEHOSTER_DATA_DIR.'
            )
        collect_report = collect_media_to_local(
            sources,
            media_root=root,
            referenced_only=referenced_only,
            delete_extra=delete_extra,
            dry_run=dry_run,
            stdout=stdout,
        )

    final_report = collect_report or MediaDeployReport(
        mode='local',
        media_root=root,
        dry_run=dry_run,
        referenced_only=referenced_only,
        missing_db_files=verify_media_integrity(root),
    )

    if remote:
        config = resolve_media_deploy_config(
            plugins=active_plugins,
            context=context,
            host=host,
            user=user,
            remote_dir=remote_dir,
            ssh_port=ssh_port,
            ssh_key=ssh_key,
            remote_group=remote_group,
        )
        relative_paths = get_referenced_media_paths() if referenced_only else None

        remote_report: MediaDeployReport | None = None
        for plugin in active_plugins:
            custom_result = plugin.deploy_media(root, config, relative_paths, context)
            if custom_result is not None:
                remote_report = custom_result
                break

        if remote_report is None:
            if config.backend != 'rsync':
                raise ValueError(
                    f'Unsupported built-in media deploy backend "{config.backend}". '
                    'Use "rsync" or implement ImportPlugin.deploy_media().'
                )
            remote_report = deploy_media_rsync(
                root,
                config,
                relative_paths=relative_paths,
                delete_extra=delete_extra,
                dry_run=dry_run,
                stdout=stdout,
            )

        # Merge collection metrics into the returned remote report
        if collect_report is not None:
            remote_report.files_scanned = collect_report.files_scanned
            remote_report.files_copied = collect_report.files_copied
            remote_report.files_unchanged = collect_report.files_unchanged
            remote_report.files_deleted = collect_report.files_deleted
            remote_report.warnings = list(collect_report.warnings) + list(remote_report.warnings)
            remote_report.errors = list(collect_report.errors) + list(remote_report.errors)
        final_report = remote_report

    for plugin in active_plugins:
        plugin.post_deploy_media(final_report, context)

    return final_report
