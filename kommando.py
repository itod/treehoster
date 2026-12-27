#!/usr/bin/env python
"""Thin two-letter shortcut wrapper around standard Django `manage.py` commands.

Examples:
    python kommando.py re        -> python manage.py rebuild_db
    python kommando.py se        -> python manage.py seed_enums
    python kommando.py im        -> python manage.py import_tree
    python kommando.py ic        -> python manage.py import_citations
    python kommando.py is        -> python manage.py import_site
    python kommando.py gp        -> python manage.py geocode_places
    python kommando.py dm        -> python manage.py deploy_media
    python kommando.py ld        -> python manage.py list_deployments
    python kommando.py vc        -> python manage.py validate_config
    python kommando.py id        -> python manage.py init_deployment
    python kommando.py build     -> python manage.py build_deployment
    python kommando.py prev      -> python manage.py preview_deployment
    python kommando.py rc        -> python manage.py render_deploy_configs
    python kommando.py push      -> python manage.py push_deployment
    python kommando.py ccd       -> python manage.py clear_cache
    python kommando.py df        -> python manage.py dump_fixtures
    python kommando.py te        -> python manage.py test trees
"""

import os
import sys

from django.core.management import execute_from_command_line


ALIASES = {
    're': ['rebuild_db'],
    'rebuild': ['rebuild_db'],
    'se': ['seed_enums'],
    'seed': ['seed_enums'],
    'im': ['import_tree'],
    'import': ['import_tree'],
    'ic': ['import_citations'],
    'importcitations': ['import_citations'],
    'is': ['import_site'],
    'importsite': ['import_site'],
    'gp': ['geocode_places'],
    'geocode': ['geocode_places'],
    'si': ['rebuild_search_index'],
    'reindex': ['rebuild_search_index'],
    'dm': ['deploy_media'],
    'deploymedia': ['deploy_media'],
    'ld': ['list_deployments'],
    'listdeps': ['list_deployments'],
    'vc': ['validate_config'],
    'validate': ['validate_config'],
    'id': ['init_deployment'],
    'initdep': ['init_deployment'],
    'build': ['build_deployment'],
    'prev': ['preview_deployment'],
    'preview': ['preview_deployment'],
    'rc': ['render_deploy_configs'],
    'renderconfigs': ['render_deploy_configs'],
    'push': ['push_deployment'],
    'ccd': ['clear_cache'],
    'clearcachedir': ['clear_cache'],
    'df': ['dump_fixtures'],
    'dumpfix': ['dump_fixtures'],
    'te': ['test', 'trees'],
    'test': ['test', 'trees'],
}


def main():
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'treehoster.settings')

    if len(sys.argv) < 2 or sys.argv[1] not in ALIASES:
        print('Usage: python kommando.py (re|se|im|ic|is|gp|dm|ld|vc|id|build|prev|rc|push|ccd|df|te) [extra manage.py args...]')
        print('Or invoke standard Django commands directly: python manage.py help')
        sys.exit(1)

    alias = sys.argv[1]
    extra_args = sys.argv[2:]
    mapped = list(ALIASES[alias])

    # If user passes an explicit test target like `python kommando.py te trees.tests.FanViewTests`,
    # don't duplicate the default `trees` target.
    if mapped == ['test', 'trees'] and any(not arg.startswith('-') for arg in extra_args):
        mapped = ['test']

    execute_from_command_line(['manage.py', *mapped, *extra_args])


if __name__ == '__main__':
    main()
