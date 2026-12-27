"""Idempotent pure-Python importer for Website settings, Pages, PageImages, and Main Menu."""

import datetime
import hashlib
from pathlib import Path
import shutil
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils.text import slugify

from trees.importers.base import (
    DEFAULT_MEDIA_EXTENSIONS,
    ImportContext,
    ImportPlugin,
    MenuItemSpec,
    PageImageSpec,
    PageSpec,
    SiteConfigSpec,
    load_plugins,
    resolve_data_dir,
)
from trees.models import (
    MenuItem,
    MenuItemTarget,
    Page,
    PageImage,
    Person,
    Tree,
    Website,
)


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


def _atid_variants(atid: str) -> tuple[str, ...]:
    raw = str(atid or '').strip()
    if not raw:
        return ()
    stripped = raw.strip('@')
    if not stripped:
        return (raw,)
    return (raw, stripped, f'@{stripped}@')


def _parse_pub_date(value) -> datetime.date | None:
    if value is None or value == '':
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    return datetime.date.fromisoformat(raw)


def _bundle_asset_slug(page_slug: str, filename: str) -> str:
    """Return a deterministic, collision-free <=120-char slug for a page-bundle asset."""
    path = Path(filename)
    stem_part = slugify(path.stem) or 'asset'
    ext_part = slugify(path.suffix.lstrip('.')) or 'bin'
    candidate = f'{page_slug}--{stem_part}-{ext_part}'
    if len(candidate) <= 120:
        return candidate
    digest = hashlib.sha1(f'{page_slug}/{filename}'.encode('utf-8')).hexdigest()[:10]
    prefix_max = 120 - len(digest) - len(ext_part) - 2
    prefix = candidate[:prefix_max].rstrip('-_')
    return f'{prefix}-{digest}-{ext_part}'[:120]


def _discover_page_bundle_assets(page_dir: Path) -> list[Path]:
    """Discover supported image/file assets under `<page_dir>/images/` and `<page_dir>/files/`."""
    discovered: list[Path] = []
    seen_names: set[str] = set()
    for subdir_name in ('images', 'files'):
        subdir = page_dir / subdir_name
        if not subdir.is_dir():
            continue
        for entry in sorted(subdir.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_file() or entry.name.startswith('.'):
                continue
            if entry.suffix.lower() not in DEFAULT_MEDIA_EXTENSIONS:
                continue
            key = entry.name.lower()
            if key in seen_names:
                continue
            seen_names.add(key)
            discovered.append(entry)
    return discovered


def _sync_page_image_file(
    src_path: Path,
    slug: str,
    media_root: Path,
    *,
    page_slug: str | None = None,
) -> str:
    """Copy ``src_path`` deterministically into ``media_root/pages/`` if changed.

    When ``page_slug`` is provided, files are placed at ``pages/<page_slug>/<filename>``
    to preserve exact filenames and prevent cross-page or same-stem extension collisions.
    Otherwise, top-level site images are stored at ``pages/<slug><ext>``.
    """
    if not src_path.is_file():
        raise FileNotFoundError(f'Page image file not found: {src_path}')
    if page_slug:
        rel_path = f'pages/{page_slug}/{src_path.name}'
    else:
        ext = src_path.suffix.lower() or '.jpg'
        rel_path = f'pages/{slug}{ext}'
    dst_path = media_root / rel_path
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if not (
        dst_path.is_file()
        and dst_path.stat().st_size == src_path.stat().st_size
        and _sha256_file(dst_path) == _sha256_file(src_path)
    ):
        shutil.copy2(src_path, dst_path)
    return rel_path


def _resolve_tree_by_name(name: str | None, fallback: Tree | None = None) -> Tree | None:
    if name:
        found = Tree.objects.filter(name=name).first()
        if found is not None:
            return found
    return fallback


def run_site_import(
    *,
    plugins: list[ImportPlugin] | None = None,
    data_dir=None,
    plugin_specs=None,
    deployment=None,
    options: dict | None = None,
    media_root: Path | None = None,
    stdout: Any = None,
) -> dict[str, Any]:
    """Import Website config, Pages, PageImages, and Main Menu items from plugins & active deployment."""
    from trees.deployments import get_active_deployment

    resolved_data_dir = resolve_data_dir(data_dir)
    active_plugins = (
        list(plugins)
        if plugins is not None
        else load_plugins(data_dir=resolved_data_dir, plugin_specs=plugin_specs)
    )
    active_deployment = (
        deployment
        if deployment is not None
        else get_active_deployment(
            data_dir=resolved_data_dir,
            plugin_specs=plugin_specs,
            plugins=active_plugins,
            stdout=stdout,
        )
    )
    opts = dict(options or {})
    context = ImportContext(
        data_dir=resolved_data_dir,
        options=opts,
        stdout=stdout,
        deployment=active_deployment,
    )

    site_config: SiteConfigSpec | None = None
    page_specs: list[PageSpec] = []
    image_specs: list[PageImageSpec] = []
    menu_specs: list[MenuItemSpec] = []

    for plugin in active_plugins:
        cfg = plugin.get_site_config(context)
        if cfg is not None:
            site_config = cfg
        page_specs.extend(plugin.get_pages(context) or [])
        image_specs.extend(plugin.get_page_images(context) or [])
        menu_specs.extend(plugin.get_menu_items(context) or [])

    if active_deployment is not None:
        site_config = active_deployment.to_site_config_spec()
        if active_deployment.pages:
            page_specs = list(active_deployment.pages)
        if active_deployment.page_images:
            image_specs = list(active_deployment.page_images)
        if active_deployment.menu_items:
            menu_specs = list(active_deployment.menu_items)

    if site_config is None and not page_specs and not image_specs and not menu_specs:
        return {
            'website': Website.get_active(),
            'pages_upserted': 0,
            'images_upserted': 0,
            'menu_items_synced': 0,
        }

    root_media = Path(media_root or settings.MEDIA_ROOT)

    with transaction.atomic():
        if site_config is not None:
            # Prefer updating the existing active Website row (pk=1 seeded by seed_enums)
            # so context_processors (`Website.get_active()`) always picks up the configured site.
            website = Website.get_active()
            if website is None:
                website = Website.objects.create(
                    code=site_config.code or 'treehoster',
                    title=site_config.title or 'Tree Hoster',
                )
            if site_config.code:
                website.code = site_config.code
            if site_config.title is not None:
                website.title = site_config.title
            website.subtitle = site_config.subtitle
            website.copyright = site_config.copyright
            website.head_html = site_config.head_html
            website.require_login = site_config.require_login
            website.default_basemap = (site_config.default_basemap or 'archival').strip() or 'archival'
            website.contact_name = site_config.contact_name
            website.contact_bio = site_config.contact_bio
            website.contact_email = site_config.contact_email
            primary_tree = None
            if site_config.primary_tree_name:
                primary_tree = _resolve_tree_by_name(site_config.primary_tree_name)
            if primary_tree is None:
                primary_tree = Tree.objects.order_by('id').first()
            if primary_tree is not None:
                website.primary_tree = primary_tree
            website.save()
        else:
            website = Website.get_active()
            if website is None:
                website = Website.objects.create(code='treehoster', title='Tree Hoster')

        # 1. Upsert Pages (and queue auto-discovered page-bundle assets)
        pages_by_slug: dict[str, Page] = {
            p.slug: p for p in Page.objects.filter(website=website)
        }
        pages_upserted = 0
        bundle_managed_page_slugs: set[str] = set()
        discovered_image_specs: list[PageImageSpec] = []
        explicit_keys: set[tuple[str, str]] = {
            (img_spec.page_slug or '', img_spec.image_path.name.lower())
            for img_spec in image_specs
            if img_spec.page_slug
        }

        for spec in page_specs:
            resolved_html_path = spec.html_path
            if resolved_html_path is None and spec.page_dir is not None:
                resolved_html_path = spec.page_dir / 'body.html'
            if resolved_html_path is not None:
                if not resolved_html_path.is_file():
                    raise FileNotFoundError(f'Page HTML file not found: {resolved_html_path}')
                body_html = resolved_html_path.read_text(encoding='utf-8')
            else:
                body_html = spec.body_html

            resolved_preview_path = spec.preview_html_path
            if resolved_preview_path is None and spec.page_dir is not None:
                candidate_preview = spec.page_dir / 'preview.html'
                if candidate_preview.is_file():
                    resolved_preview_path = candidate_preview
            if resolved_preview_path is not None:
                if not resolved_preview_path.is_file():
                    raise FileNotFoundError(f'Page preview HTML file not found: {resolved_preview_path}')
                preview_html = resolved_preview_path.read_text(encoding='utf-8')
            else:
                preview_html = spec.preview_html

            pub_date = _parse_pub_date(spec.pub_date)
            page_tree = _resolve_tree_by_name(spec.tree_name, fallback=website.primary_tree)
            page, _ = Page.objects.update_or_create(
                website=website,
                slug=spec.slug,
                defaults={
                    'tree': page_tree,
                    'title': spec.title,
                    'short_title': spec.short_title,
                    'summary': spec.summary,
                    'preview_html': preview_html,
                    'body_html': body_html,
                    'pub_date': pub_date,
                    'visibility': spec.visibility,
                    'show_in_footer': spec.show_in_footer,
                    'show_gallery': spec.show_gallery,
                    'sort_order': spec.sort_order,
                },
            )
            if spec.related_person_atids:
                variants = set()
                for atid in spec.related_person_atids:
                    variants.update(_atid_variants(atid))
                person_qs = Person.objects.filter(atid__in=variants)
                if page_tree is not None:
                    person_qs = person_qs.filter(tree=page_tree)
                page.related_people.set(list(person_qs))
            else:
                page.related_people.clear()

            if spec.page_dir is not None and spec.auto_discover_images:
                bundle_managed_page_slugs.add(page.slug)
                for idx, asset_path in enumerate(_discover_page_bundle_assets(spec.page_dir), start=1):
                    if (page.slug, asset_path.name.lower()) in explicit_keys:
                        continue
                    discovered_image_specs.append(
                        PageImageSpec(
                            slug=_bundle_asset_slug(page.slug, asset_path.name),
                            image_path=asset_path,
                            page_slug=page.slug,
                            sort_order=idx * 10,
                        )
                    )

            pages_by_slug[page.slug] = page
            pages_upserted += 1

        # Link home_page if requested
        if site_config is not None and site_config.home_page_slug:
            home_page = pages_by_slug.get(site_config.home_page_slug)
            if home_page is None:
                home_page = Page.objects.filter(website=website, slug=site_config.home_page_slug).first()
            if home_page is not None:
                website.home_page = home_page
                website.save(update_fields=['home_page'])

        # 2. Upsert PageImages (auto-discovered bundle assets + explicit PageImageSpecs)
        images_upserted = 0
        active_slugs_by_page: dict[str, set[str]] = {
            pslug: set() for pslug in bundle_managed_page_slugs
        }
        for img_spec in (*discovered_image_specs, *image_specs):
            target_page = pages_by_slug.get(img_spec.page_slug) if img_spec.page_slug else None
            rel_media_path = _sync_page_image_file(
                img_spec.image_path,
                img_spec.slug,
                root_media,
                page_slug=target_page.slug if target_page is not None else None,
            )
            PageImage.objects.update_or_create(
                website=website,
                slug=img_spec.slug,
                defaults={
                    'page': target_page,
                    'image': rel_media_path,
                    'original_filename': img_spec.image_path.name,
                    'alt_text': img_spec.alt_text,
                    'caption': img_spec.caption,
                    'sort_order': img_spec.sort_order,
                },
            )
            if target_page is not None and target_page.slug in active_slugs_by_page:
                active_slugs_by_page[target_page.slug].add(img_spec.slug)
            images_upserted += 1

        # Remove stale PageImage rows on bundle-managed pages when source files were deleted
        for pslug, keep_slugs in active_slugs_by_page.items():
            page_obj = pages_by_slug.get(pslug)
            if page_obj is not None:
                PageImage.objects.filter(website=website, page=page_obj).exclude(
                    slug__in=keep_slugs
                ).delete()

        # 3. Sync Main Menu items if plugin declared any
        menu_items_synced = 0
        if menu_specs:
            MenuItem.objects.filter(website=website).delete()

            def _create_item(mspec: MenuItemSpec, parent_obj: MenuItem | None = None) -> MenuItem:
                target_page = pages_by_slug.get(mspec.page_slug) if mspec.page_slug else None
                target_tree = _resolve_tree_by_name(mspec.tree_name) if mspec.tree_name else None
                item = MenuItem.objects.create(
                    website=website,
                    parent=parent_obj,
                    label=mspec.label,
                    target_type=mspec.target_type or MenuItemTarget.PAGE,
                    page=target_page,
                    tree=target_tree,
                    custom_url=mspec.custom_url,
                    sort_order=mspec.sort_order,
                    is_visible=mspec.is_visible,
                    open_in_new_tab=mspec.open_in_new_tab,
                )
                return item

            for top_spec in menu_specs:
                top_obj = _create_item(top_spec, parent_obj=None)
                menu_items_synced += 1
                for child_spec in top_spec.children:
                    _create_item(child_spec, parent_obj=top_obj)
                    menu_items_synced += 1

    _emit(
        stdout,
        f'Site import complete for "{website.title}": '
        f'{pages_upserted} page(s), {images_upserted} image(s), {menu_items_synced} menu item(s).',
    )
    return {
        'website': website,
        'pages_upserted': pages_upserted,
        'images_upserted': images_upserted,
        'menu_items_synced': menu_items_synced,
    }
