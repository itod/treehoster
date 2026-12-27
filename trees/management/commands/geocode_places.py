"""Standard Django management command to sync and geocode Place records with an offline JSON cache."""

import os
from pathlib import Path
import subprocess
import sys
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count

from trees.deployments import discover_deployments
from trees.geocoding import (
    geocode_place_record,
    load_place_cache,
    save_place_cache,
    sync_tree_places,
)
from trees.importers.base import ImportContext, load_plugins, resolve_data_dir
from trees.models import Place, Tree


class Command(BaseCommand):
    help = 'Sync Place records and geocode unmapped places via GOV + Nominatim into a reusable JSON cache.'

    def add_arguments(self, parser):
        parser.add_argument('--tree', dest='tree_name', default=None, help='Target a specific tree name.')
        parser.add_argument('--deployment', dest='deployment_slug', default=None, help='Run against a built deployment DB.')
        parser.add_argument('--all-deployments', action='store_true', default=False, help='Run across all built deployments.')
        parser.add_argument('--cache', dest='cache_path', default=None, help='Path to place_coords.json cache.')
        parser.add_argument('--offline', action='store_true', default=False, help='Only apply local cache/overrides without network requests.')
        parser.add_argument(
            '--provider',
            choices=('auto', 'gov', 'nominatim'),
            default='auto',
            help='Geocoding provider preference (default: auto = GOV for European places + Nominatim fallback).',
        )
        parser.add_argument('--retry-failed', action='store_true', default=False, help='Retry places previously cached as failed.')
        parser.add_argument('--limit', type=int, default=0, help='Maximum number of new online geocoding lookups (0 = unlimited).')
        parser.add_argument('--report', action='store_true', default=False, help='Print unmapped places report without querying network.')
        parser.add_argument('--data-dir', dest='data_dir', default=None)

    def handle(self, *args, **options):
        # Delegate to deployment subprocess when --deployment or --all-deployments is passed
        if options['all_deployments'] or options['deployment_slug']:
            all_deps = discover_deployments(data_dir=options['data_dir'], stdout=self.stdout)
            if options['all_deployments']:
                slugs = list(all_deps.keys())
            else:
                slug = options['deployment_slug'].strip().lower()
                if slug not in all_deps:
                    raise CommandError(f'Unknown deployment "{slug}". Available: {", ".join(sorted(all_deps.keys()))}')
                slugs = [slug]

            manage_py = str(Path(settings.BASE_DIR) / 'manage.py')
            for slug in slugs:
                self.stdout.write(self.style.MIGRATE_HEADING(f'\n=== Geocoding deployment: {slug} ==='))
                env = os.environ.copy()
                env['TREEHOSTER_DEPLOYMENT'] = slug
                if options['data_dir']:
                    env['TREEHOSTER_DATA_DIR'] = str(Path(options['data_dir']).expanduser().resolve())
                cmd = [sys.executable, manage_py, 'geocode_places', '--provider', options['provider']]
                if options['cache_path']:
                    cmd.extend(['--cache', options['cache_path']])
                if options['offline']:
                    cmd.append('--offline')
                if options['retry_failed']:
                    cmd.append('--retry-failed')
                if options['limit']:
                    cmd.extend(['--limit', str(options['limit'])])
                if options['report']:
                    cmd.append('--report')
                res = subprocess.run(cmd, env=env, check=False)
                if res.returncode != 0:
                    raise CommandError(f'geocode_places failed for "{slug}" (exit {res.returncode}).')
            return

        data_dir = resolve_data_dir(options['data_dir'])
        plugins = load_plugins(data_dir=data_dir)
        context = ImportContext(data_dir=data_dir, stdout=self.stdout)

        cache_path = None
        if options['cache_path']:
            cache_path = Path(options['cache_path']).expanduser()
        else:
            for plugin in plugins:
                cp = plugin.get_place_cache_path(context)
                if cp is not None:
                    cache_path = Path(cp).expanduser()
                    break
            if cache_path is None and data_dir is not None:
                cache_path = data_dir / 'place_coords.json'
            if cache_path is None:
                cache_path = Path(settings.BASE_DIR) / 'place_coords.json'

        overrides = {}
        for plugin in plugins:
            overrides.update(plugin.get_place_overrides(context) or {})

        trees_qs = Tree.objects.all().order_by('id')
        if options['tree_name'] is not None and str(options['tree_name']).strip():
            t_arg = str(options['tree_name']).strip()
            if t_arg.isdigit():
                trees_qs = trees_qs.filter(id=int(t_arg))
            else:
                from django.db.models import Q
                trees_qs = trees_qs.filter(Q(slug__iexact=t_arg) | Q(name__iexact=t_arg))
        trees = list(trees_qs)
        if not trees:
            raise CommandError('No matching trees found in database.')

        for tree in trees:
            sync_res = sync_tree_places(
                tree,
                cache_paths=[cache_path] if cache_path.is_file() else [],
                overrides=overrides,
            )
            self.stdout.write(
                f'Synced "{tree.name}": {sync_res["places_total"]} places '
                f'({sync_res["places_geocoded"]} geocoded, {sync_res["events_linked"]} events linked).'
            )

        if options['report'] or options['offline']:
            for tree in trees:
                unmapped = list(Place.objects.filter(tree=tree, latitude__isnull=True).order_by('name'))
                self.stdout.write(f'Unmapped places in "{tree.name}" ({len(unmapped)}):')
                for up in unmapped[:50]:
                    self.stdout.write(f'  - {up.name} [key={up.canonical_key}]')
                if len(unmapped) > 50:
                    self.stdout.write(f'  ... (+{len(unmapped) - 50} more)')
            return

        cache_data = load_place_cache(cache_path)
        limit = int(options['limit'] or 0)
        queried = 0
        resolved_new = 0
        failed_new = 0
        last_nom_time = 0.0

        for tree in trees:
            unmapped_places = list(
                Place.objects.filter(tree=tree, latitude__isnull=True)
                .annotate(ev_cnt=Count('event_set'))
                .order_by('-ev_cnt', 'id')
            )
            for place in unmapped_places:
                if limit and queried >= limit:
                    break
                ck = place.canonical_key
                prev = cache_data.get(ck)
                if prev:
                    if prev.get('lat') is not None and prev.get('lng') is not None:
                        place.latitude = float(prev['lat'])
                        place.longitude = float(prev['lng'])
                        place.precision = prev.get('precision') or place.precision
                        place.geocode_source = prev.get('source') or 'cache'
                        place.gov_id = prev.get('gov_id') or ''
                        place.save(update_fields=['latitude', 'longitude', 'precision', 'geocode_source', 'gov_id'])
                        continue
                    if prev.get('failed') and not options['retry_failed']:
                        continue

                # Respect Nominatim 1 req/sec rate limit between Nominatim calls
                if last_nom_time > 0:
                    elapsed = time.monotonic() - last_nom_time
                    if elapsed < 1.05:
                        time.sleep(1.05 - elapsed)

                queried += 1
                res = geocode_place_record(place, provider=options['provider'], rate_limit_sec=1.05)
                if not res or res.get('source') == 'nominatim':
                    last_nom_time = time.monotonic()
                else:
                    last_nom_time = 0.0
                    time.sleep(0.15)

                if res:
                    place.latitude = res['lat']
                    place.longitude = res['lng']
                    place.precision = res['precision']
                    place.geocode_source = res['source']
                    place.gov_id = res.get('gov_id', '')[:64]
                    place.save(update_fields=['latitude', 'longitude', 'precision', 'geocode_source', 'gov_id'])
                    cache_data[ck] = {
                        'lat': res['lat'],
                        'lng': res['lng'],
                        'precision': res['precision'],
                        'source': res['source'],
                        'gov_id': res.get('gov_id', ''),
                        'display_name': res.get('display_name', place.name),
                    }
                    resolved_new += 1
                    self.stdout.write(
                        f'  [{queried}] OK ({res["source"]}/{res["precision"]}) {place.name} -> {res["lat"]}, {res["lng"]}'
                    )
                else:
                    cache_data[ck] = {
                        'lat': None,
                        'lng': None,
                        'failed': True,
                        'display_name': place.name,
                    }
                    failed_new += 1
                    self.stdout.write(self.style.WARNING(f'  [{queried}] MISS {place.name}'))

                # Checkpoint cache every 15 lookups so progress is never lost
                if queried % 15 == 0:
                    save_place_cache(cache_path, cache_data)

        save_place_cache(cache_path, cache_data)
        self.stdout.write(
            self.style.SUCCESS(
                f'Geocoding complete: queried={queried}, resolved={resolved_new}, missed={failed_new}. '
                f'Cache saved to {cache_path}'
            )
        )
