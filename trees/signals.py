"""Django signal receivers that keep SearchDocument & SQLite FTS5 in sync."""

from django.db.models.signals import post_delete, post_migrate, post_save
from django.dispatch import receiver

from trees.models import (
    Citation,
    CitationImage,
    Event,
    EventCitation,
    FamilyMembership,
    Page,
    Person,
    PersonCitation,
    Place,
    Source,
    SearchEntityType,
    Tag,
    TagMembership,
    Transcription,
    Tree,
)
from trees.search import (
    delete_search_doc,
    ensure_sqlite_fts,
    index_citation,
    index_event,
    index_page,
    index_person,
    index_place,
    index_source,
    index_tag,
    is_search_indexing_suspended,
)


@receiver(post_migrate)
def _on_post_migrate(sender, using='default', **kwargs):
    if getattr(sender, 'name', '') == 'trees':
        Tree.invalidate_slug_cache()
        ensure_sqlite_fts(using=using, force_rebuild_if_created=True)


@receiver(post_save, sender=Tree)
@receiver(post_delete, sender=Tree)
def _on_tree_change(sender, instance, **kwargs):
    Tree.invalidate_slug_cache()


@receiver(post_save, sender=Person)
def _on_person_save(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    index_person(instance.id, using=using)
    # Refresh linked events, family events, citations, places, and tags so visibility/name changes propagate
    event_ids = set(
        Event.objects.using(using).filter(person_id=instance.id).values_list('id', flat=True)
    )
    fam_ids = list(
        FamilyMembership.objects.using(using).filter(
            person_id=instance.id,
            role_code__in=('father', 'mother'),
        ).values_list('family_id', flat=True)
    )
    if fam_ids:
        event_ids.update(
            Event.objects.using(using).filter(family_id__in=fam_ids).values_list('id', flat=True)
        )
    for eid in event_ids:
        index_event(eid, using=using)

    cite_ids = set(
        PersonCitation.objects.using(using).filter(person_id=instance.id).values_list('citation_id', flat=True)
    )
    if event_ids:
        cite_ids.update(
            EventCitation.objects.using(using).filter(event_id__in=event_ids).values_list('citation_id', flat=True)
        )
        place_ids = set(
            Event.objects.using(using)
            .filter(id__in=event_ids, place_id__isnull=False)
            .values_list('place_id', flat=True)
        )
        for pl_id in place_ids:
            index_place(pl_id, using=using)
    for cid in cite_ids:
        index_citation(cid, using=using)
    for tid in TagMembership.objects.using(using).filter(person_id=instance.id).values_list('tag_id', flat=True):
        index_tag(tid, using=using)


@receiver(post_delete, sender=Person)
def _on_person_delete(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    delete_search_doc(SearchEntityType.PERSON, instance.id, using=using)


@receiver(post_save, sender=Event)
def _on_event_save(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    index_event(instance.id, using=using)
    if instance.person_id:
        index_person(instance.person_id, using=using)
    if instance.place_id:
        index_place(instance.place_id, using=using)
    for cid in EventCitation.objects.using(using).filter(event_id=instance.id).values_list('citation_id', flat=True):
        index_citation(cid, using=using)


@receiver(post_delete, sender=Event)
def _on_event_delete(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    delete_search_doc(SearchEntityType.EVENT, instance.id, using=using)
    if instance.place_id:
        index_place(instance.place_id, using=using)


@receiver(post_save, sender=FamilyMembership)
@receiver(post_delete, sender=FamilyMembership)
def _on_family_membership_change(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended() or not instance.family_id:
        return
    if instance.role_code in ('father', 'mother'):
        for eid in Event.objects.using(using).filter(family_id=instance.family_id).values_list('id', flat=True):
            index_event(eid, using=using)


@receiver(post_save, sender=Citation)
def _on_citation_save(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    index_citation(instance.id, using=using)


@receiver(post_delete, sender=Citation)
def _on_citation_delete(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    delete_search_doc(SearchEntityType.CITATION, instance.id, using=using)


@receiver(post_save, sender=Transcription)
@receiver(post_delete, sender=Transcription)
@receiver(post_save, sender=CitationImage)
@receiver(post_delete, sender=CitationImage)
@receiver(post_save, sender=EventCitation)
@receiver(post_delete, sender=EventCitation)
@receiver(post_save, sender=PersonCitation)
@receiver(post_delete, sender=PersonCitation)
def _on_citation_child_change(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    if getattr(instance, 'citation_id', None):
        index_citation(instance.citation_id, using=using)


@receiver(post_save, sender=Source)
def _on_source_save(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    index_source(instance.id, using=using)
    for cid in Citation.objects.using(using).filter(source_id=instance.id).values_list('id', flat=True):
        index_citation(cid, using=using)


@receiver(post_delete, sender=Source)
def _on_source_delete(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    delete_search_doc(SearchEntityType.SOURCE, instance.id, using=using)


@receiver(post_save, sender=Place)
def _on_place_save(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    index_place(instance.id, using=using)


@receiver(post_delete, sender=Place)
def _on_place_delete(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    delete_search_doc(SearchEntityType.PLACE, instance.id, using=using)


@receiver(post_save, sender=Page)
def _on_page_save(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    index_page(instance.id, using=using)


@receiver(post_delete, sender=Page)
def _on_page_delete(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    delete_search_doc(SearchEntityType.PAGE, instance.id, using=using)


@receiver(post_save, sender=Tag)
def _on_tag_save(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    index_tag(instance.id, using=using)


@receiver(post_delete, sender=Tag)
def _on_tag_delete(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    delete_search_doc(SearchEntityType.TAG, instance.id, using=using)


@receiver(post_save, sender=TagMembership)
@receiver(post_delete, sender=TagMembership)
def _on_tag_membership_change(sender, instance, using='default', **kwargs):
    if is_search_indexing_suspended():
        return
    if getattr(instance, 'tag_id', None):
        index_tag(instance.tag_id, using=using)
    if getattr(instance, 'person_id', None):
        index_person(instance.person_id, using=using)
