"""Standard Django management command to rebuild the full-text search index."""

from django.core.management.base import BaseCommand, CommandError

from trees.models import Tree
from trees.search import rebuild_search_index


class Command(BaseCommand):
    help = 'Rebuild the full-text search index (SearchDocument + SQLite FTS5) for all trees/pages or one tree.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--tree-id',
            dest='tree_id',
            type=int,
            default=None,
            help='Only rebuild search documents for this specific Tree ID.',
        )

    def handle(self, *args, **options):
        tree = None
        if options['tree_id'] is not None:
            tree = Tree.objects.filter(id=options['tree_id']).first()
            if tree is None:
                raise CommandError(f'Tree not found: id={options["tree_id"]}')

        counts = rebuild_search_index(tree=tree, stdout=self.stdout)
        total = sum(counts.values())
        self.stdout.write(self.style.SUCCESS(f'Done: {total} search document(s) indexed.'))
