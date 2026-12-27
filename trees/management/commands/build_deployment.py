"""Standard Django management command to build one or all deployments locally in isolation."""

import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from trees.deployments import (
    deployment_db_path,
    deployment_media_dir,
    discover_deployments,
    get_sqlite_referenced_media_paths,
)


def _summarize_built_sqlite(db_path: Path) -> dict:
    """Inspect a freshly built deployment SQLite DB without mutating Django's active connection."""
    info = {
        'trees': [],
        'people_count': 0,
        'citations_count': 0,
        'pages_count': 0,
        'menu_items_count': 0,
        'website_title': '',
        'website_require_login': False,
        'media_refs': 0,
    }
    if not db_path.is_file():
        return info
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        info['people_count'] = cur.execute('SELECT COUNT(*) FROM trees_person').fetchone()[0]
        info['citations_count'] = cur.execute('SELECT COUNT(*) FROM trees_citation').fetchone()[0]
        info['pages_count'] = cur.execute('SELECT COUNT(*) FROM trees_page').fetchone()[0]
        info['menu_items_count'] = cur.execute('SELECT COUNT(*) FROM trees_menu_item').fetchone()[0]

        site_row = cur.execute(
            'SELECT title, require_login FROM trees_website ORDER BY id LIMIT 1'
        ).fetchone()
        if site_row:
            info['website_title'] = site_row[0]
            info['website_require_login'] = bool(site_row[1])

        tree_rows = cur.execute(
            'SELECT t.name, t.root_scope, t.me_generation_offset, t.me_gender_code, '
            '       rp.given_name, rp.family_name, rp.year_range, '
            '       mp.given_name, mp.family_name '
            'FROM trees_tree t '
            'LEFT JOIN trees_person rp ON t.root_person_id = rp.id '
            'LEFT JOIN trees_person mp ON t.me_person_id = mp.id '
            'ORDER BY t.id'
        ).fetchall()
        for row in tree_rows:
            name, scope, offset, me_gender, r_giv, r_fam, r_yrs, m_giv, m_fam = row
            root_str = f'{r_giv or ""} {r_fam or ""} ({r_yrs or ""})'.strip() if (r_giv or r_fam) else '(none)'
            if m_giv or m_fam:
                me_str = f'{m_giv or ""} {m_fam or ""}'.strip()
            elif offset:
                me_str = f'(pruned; offset={offset}, gender={me_gender or "unknown"})'
            else:
                me_str = '(none)'
            info['trees'].append({
                'name': name,
                'root_scope': scope,
                'root_str': root_str,
                'me_str': me_str,
            })
    finally:
        conn.close()
    info['media_refs'] = len(get_sqlite_referenced_media_paths(db_path))
    return info


class Command(BaseCommand):
    help = 'Build one (or --all) TreeHoster deployments into isolated .deployments/<slug>/ directories.'

    def add_arguments(self, parser):
        parser.add_argument(
            'slug',
            nargs='?',
            default=None,
            help='Deployment slug to build (omit when using --all).',
        )
        parser.add_argument(
            '--all',
            dest='build_all',
            action='store_true',
            default=False,
            help='Build every discovered deployment.',
        )
        parser.add_argument(
            '--data-dir',
            dest='data_dir',
            default=None,
            help='External data directory (overrides TREEHOSTER_DATA_DIR).',
        )
        parser.add_argument(
            '--plugin',
            dest='plugins',
            action='append',
            default=None,
            help='Importer plugin Python file path or dotted module path (repeatable).',
        )
        parser.add_argument(
            '--skip-citations',
            action='store_true',
            default=False,
            help='Skip XML citation archive import.',
        )
        parser.add_argument(
            '--no-lob',
            action='store_true',
            default=False,
            help='Skip generating Land of Birth (`lob::*`) tags.',
        )
        parser.add_argument(
            '--no-surname-origin',
            action='store_true',
            default=False,
            help='Skip generating Origin of Surname (`sur::*`) tags.',
        )
        parser.add_argument(
            '--no-fixtures',
            action='store_true',
            default=False,
            help='Skip loading fixtures during rebuild_db.',
        )
        parser.add_argument(
            '--skip-media-check',
            action='store_true',
            default=False,
            help='Skip running `deploy_media --check` after build.',
        )

    def handle(self, *args, **options):
        all_deps = discover_deployments(
            data_dir=options['data_dir'],
            plugin_specs=options['plugins'],
            stdout=self.stdout,
        )
        if not all_deps:
            raise CommandError('No deployments discovered. Check TREEHOSTER_DATA_DIR / deployments/.')

        if options['build_all']:
            targets = list(all_deps.values())
        elif options['slug']:
            slug = options['slug'].strip().lower()
            if slug not in all_deps:
                raise CommandError(
                    f'Unknown deployment "{slug}". Available: {", ".join(sorted(all_deps.keys()))}'
                )
            targets = [all_deps[slug]]
        else:
            raise CommandError('Specify a deployment <slug> or pass --all.')

        manage_py = str(Path(settings.BASE_DIR) / 'manage.py')

        for spec in targets:
            self.stdout.write(self.style.MIGRATE_HEADING(f'\n=== Building deployment: {spec.slug} ({spec.domain}) ==='))
            # Start with a clean isolated media directory so stale files from previous builds never linger
            target_media_dir = deployment_media_dir(spec.slug)
            if target_media_dir.exists():
                shutil.rmtree(target_media_dir)

            env = os.environ.copy()
            env['TREEHOSTER_DEPLOYMENT'] = spec.slug
            env['REQUIRE_LOGIN'] = '1' if spec.require_login else '0'
            env['ENABLE_LOGIN'] = '1' if spec.enable_login else '0'
            if options['data_dir']:
                env['TREEHOSTER_DATA_DIR'] = str(Path(options['data_dir']).expanduser().resolve())
            if options['plugins']:
                env['TREEHOSTER_IMPORTER'] = ','.join(options['plugins'])

            # 1. rebuild_db (into .deployments/<slug>/<db_name>.sqlite3)
            rebuild_cmd = [sys.executable, manage_py, 'rebuild_db']
            if options['no_fixtures']:
                rebuild_cmd.append('--no-fixtures')
            self._run_step('rebuild_db', rebuild_cmd, env)

            # 2. import_tree (runs GEDCOM + pruning + tags + citations + site/pages/menu)
            import_cmd = [sys.executable, manage_py, 'import_tree']
            if options['skip_citations'] or not spec.include_citations:
                import_cmd.append('--skip-citations')
            if options['no_lob']:
                import_cmd.append('--no-lob')
            if options['no_surname_origin']:
                import_cmd.append('--no-surname-origin')
            self._run_step('import_tree', import_cmd, env)

            # 3. verify media integrity
            if not options['skip_media_check']:
                check_cmd = [sys.executable, manage_py, 'deploy_media', '--check']
                self._run_step('deploy_media --check', check_cmd, env)

            db_name = spec.server.db_name if spec.server else None
            db_path = deployment_db_path(spec.slug, db_name=db_name)
            media_dir = deployment_media_dir(spec.slug)
            summary = _summarize_built_sqlite(db_path)

            self.stdout.write(self.style.SUCCESS(f'Build complete for "{spec.slug}":'))
            self.stdout.write(
                f'  Website : {summary["website_title"]} '
                f'({"LOGIN REQUIRED" if summary["website_require_login"] else "PUBLIC"})'
            )
            for t in summary['trees']:
                self.stdout.write(
                    f'  Tree    : {t["name"]} | scope={t["root_scope"]} | '
                    f'root={t["root_str"]} | me={t["me_str"]}'
                )
            self.stdout.write(
                f'  Counts  : {summary["people_count"]} people, {summary["citations_count"]} citations, '
                f'{summary["pages_count"]} pages, {summary["menu_items_count"]} menu items, '
                f'{summary["media_refs"]} media file(s)'
            )
            self.stdout.write(f'  Output  : DB={db_path} | Media={media_dir}')

    def _run_step(self, label: str, cmd: list[str], env: dict[str, str]) -> None:
        self.stdout.write(f'--> Running {label}...')
        res = subprocess.run(cmd, env=env, check=False)
        if res.returncode != 0:
            raise CommandError(f'Step "{label}" failed with exit code {res.returncode}.')
