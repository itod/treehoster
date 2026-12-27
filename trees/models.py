import datetime
from collections import OrderedDict

from django.db import models, transaction
from django.conf import settings
from django.db.models import Q, F, Prefetch, Exists, Subquery, OuterRef, Value, Sum, ExpressionWrapper
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.utils.functional import cached_property
from django.utils.safestring import mark_safe
from django.utils.html import format_html
from django.utils.text import slugify
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.contrib.auth import get_user_model
from django_cte import CTE, with_cte
from shortuuidfield import ShortUUIDField

from treehoster.utils import count_bits

from .cache import *
from .sanitizer import sanitize_transcription_html


User = get_user_model()

MAX_NUM_WITNESSES = 30

MIN_AGE=0
MAX_AGE=120

START_YEAR = 1000
END_YEAR = datetime.date.today().year
DATE_VALIDATORS = [
    MinValueValidator(datetime.date(START_YEAR,  1,  1)),
    MaxValueValidator(datetime.date(END_YEAR  , 12, 31)),
]


def OB(key):
    if '-' == key[0]:
        return F(key[1:]).desc(nulls_last=True)
    else:
        return F(key).asc(nulls_last=True)


class Visibility(models.IntegerChoices):
    PUBLIC   = 0 , _('Public')
    PRIVATE  = 1 , _('Private')
    UNLISTED = 2 , _('Unlisted')


class RootScope(models.TextChoices):
    ALL        = 'all',        _('Full tree (all people)')
    UPSTREAM   = 'upstream',   _('Upstream of root (root, ancestors & collaterals)')
    DOWNSTREAM = 'downstream', _('Downstream of root (root, spouses & descendants)')


class DomainEnumForeignKey(models.ForeignKey):
    pk_suffix = 'code'
    
    # def __init__(self, *args, **kwargs):
    #     kwargs['db_column'] =
    #     super().__init__(*args, **kwargs)
    
    def get_attname(self):
        return '%s_%s' % (self.name, self.pk_suffix)


class DomainEnumManager(models.Manager):
    def get_by_natural_key(self, code):
        return self.get(code=code)


class DomainEnum(models.Model):
    code = models.SlugField(max_length=20, primary_key=True)
    name = models.CharField(max_length=100)
    short_name = models.CharField(max_length=30)
    sort_order = models.IntegerField()
    _cache_tab = None
    
    class Meta:
        abstract = True
    
    def __str__(self):
        return self.name
    
    def natural_key(self):
        return (self.code,)
    
    def get_admin_url(self):
        return reverse("admin:%s_%s_change" % (self._meta.app_label, self._meta.model_name), args=(self.pk,))
    
    @classmethod
    def all(cls):
        cls._populate_cache()
        return cls.cached('all')
    
    @classmethod
    def _populate_cache(cls):
        if cls._cache_tab:
            assert len(cls._cache_tab)
            return
        cls._cache_tab = {}
        key = cls.__name__
        cache = DomainEnumCache.instance()
        objs = cache.get(key)
        if not objs:
            objs = tuple(cls.objects.all().order_by('sort_order'))
            cache.set(key, objs)
        cls._cache_tab['all'] = objs
        for obj in objs:
            cls._cache_tab[obj.code] = obj
    
    @classmethod
    def cached(cls, code):
        cls._populate_cache()
        obj = None
        try:
            obj = cls._cache_tab[code]
        except KeyError as ex:
            print(ex)
            # print('unknown %s cache key %s' % (cls, code,))
            print('unknown %s cache key %s: %s' % (cls, code, cls._cache_tab))
            raise ex
        return obj


class EntityManager(models.Manager):
    def get_by_natural_key(self, id):
        return self.get(id=id)


_FIRST_ID = 1

class Entity(models.Model):
    # id = ShortUUIDField(primary_key=True, unique=True, db_index=True, editable=False, blank=False, null=False)
    uuid = ShortUUIDField(unique=True, db_index=True, editable=False, blank=False, null=False)
    next_id = _FIRST_ID-1
    
    objects = EntityManager()
    
    class Meta:
        abstract = True
    
    @classmethod
    def new(cls, *args, **kwargs):
        if cls.next_id < _FIRST_ID:
            try:
                tab = cls.objects.all().order_by(OB('-id')).values('id').first()
                cls.next_id = tab['id']
            except Exception as ex:
                cls.next_id = _FIRST_ID
        cls.next_id += 1
        obj = cls(id=cls.next_id, *args, **kwargs)
        return obj
    
    def get_admin_url(self):
        return reverse("admin:%s_%s_change" % (self._meta.app_label, self._meta.model_name), args=(self.id,))


#####################
### Domain Enums  ###
#####################

class Gender(DomainEnum):
    tafel_index_addend = models.SmallIntegerField(null=False, blank=False)
    
    objects = DomainEnumManager()
    
    class Meta:
        ordering = ('sort_order',)
    
    @property
    def counterpart(self):
        code = {
            'male': 'female',
            'female': 'male',
            'unknown': 'unknown',
        }[self.code]
        return Gender.cached(code)
    
    @property
    def parent_role_code(self):
        return {
            'male': 'father',
            'female': 'mother',
            'unknown': 'father',
        }[self.code]
    
    @property
    def child_gender_name(self):
        return {
            'male': 'son',
            'female': 'daughter',
            'unknown': 'child',
        }[self.code]
    
    @property
    def sibling_gender_name(self):
        return {
            'male': 'brother',
            'female': 'sister',
            'unknown': 'sibling',
        }[self.code]
    
    @property
    def third_person_pronoun(self):
        return {
            'male': 'him',
            'female': 'her',
            'unknown': 'them',
        }[self.code]
    
    @property
    def possessive_pronoun(self):
        return {
            'male': 'his',
            'female': 'her',
            'unknown': 'their',
        }[self.code]


class Status(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        ordering = ('sort_order',)


class Role(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        ordering = ('sort_order',)


class RelationshipType(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        db_table = 'trees_relationship_type'
        ordering = ('sort_order',)
        verbose_name_plural = "relationship types"


class EventType(DomainEnum):
    class Category(models.IntegerChoices):
        PERSON  = 0 , _('Person')
        FAMILY  = 1 , _('Family')
    category = models.SmallIntegerField(choices=Category.choices)
    
    objects = DomainEnumManager()
    
    class Meta:
        db_table = 'trees_event_type'
        ordering = ('sort_order',)
        verbose_name_plural = "event types"


class SourceType(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        db_table = 'trees_source_type'
        ordering = ('sort_order',)
        verbose_name_plural = "source types"


class CitationRole(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        db_table = 'trees_citation_role'
        ordering = ('sort_order',)
        verbose_name_plural = "citation roles"


class EvidenceType(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        db_table = 'trees_evidence_type'
        ordering = ('sort_order',)
        verbose_name_plural = "evidence types"


class ConfidenceLevel(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        db_table = 'trees_confidence_level'
        ordering = ('sort_order',)
        verbose_name_plural = "confidence levels"


class Language(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        db_table = 'trees_language'
        ordering = ('sort_order',)
        verbose_name_plural = "languages"


class TranscriptionType(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        db_table = 'trees_transcription_type'
        ordering = ('sort_order',)
        verbose_name_plural = "transcription types"


class TreeAccessRole(DomainEnum):
    objects = DomainEnumManager()
    
    class Meta:
        db_table = 'trees_tree_access_role'
        ordering = ('sort_order',)
        verbose_name_plural = "tree access roles"


#####################
###   ENTITIES    ###
#####################

RESERVED_TREE_SLUGS = frozenset({'add'})


def _tree_slug_for(obj):
    cached_tree = obj._state.fields_cache.get('tree')
    if cached_tree is not None and cached_tree.slug:
        return cached_tree.slug
    return Tree.slug_for_id(obj.tree_id)


def _citation_tree_slug(obj):
    for rel in ('citation', 'event', 'person'):
        cached = obj._state.fields_cache.get(rel)
        if cached is not None:
            return _tree_slug_for(cached)
    return _tree_slug_for(obj.citation)


class Tree(Entity):
    _slug_by_id_cache = None
    # this tree is deleted if the user is deleted
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    date_created = models.DateTimeField(auto_now_add=True)
    date_modified = models.DateTimeField(auto_now=True)
    visibility = models.SmallIntegerField(choices=Visibility.choices, default=Visibility.PUBLIC)
    
    root_person = models.ForeignKey('Person', on_delete=models.SET_NULL, null=True, blank=True, related_name='root_tree_set')
    root_scope = models.CharField(max_length=16, choices=RootScope.choices, default=RootScope.ALL)
    me_person = models.ForeignKey('Person', on_delete=models.SET_NULL, null=True, blank=True, related_name='me_tree_set')
    me_generation_offset = models.PositiveSmallIntegerField(null=True, blank=True)
    me_gender = DomainEnumForeignKey(
        Gender,
        on_delete=models.PROTECT,
        db_column='me_gender_code',
        null=True,
        blank=True,
        related_name='me_offset_tree_set',
    )
    
    slug = models.SlugField(max_length=100, unique=True, db_index=True, allow_unicode=False)
    name = models.CharField(max_length=200)
    
    class Meta:
        ordering = ('date_created', 'name',)
        # unique_together = [['first_name', 'last_name']]
    
    def __str__(self):
        return f'{self.name}'
    
    def natural_key(self):
        return (self.id,)
    
    def _generate_unique_slug(self, preferred=None):
        base = slugify(preferred or self.slug or self.name or 'tree')[:90].strip('-_') or 'tree'
        if base in RESERVED_TREE_SLUGS:
            base = f'{base}-tree'
        candidate = base
        suffix = 2
        qs = Tree.objects.all()
        if self.pk is not None:
            qs = qs.exclude(pk=self.pk)
        while candidate in RESERVED_TREE_SLUGS or qs.filter(slug=candidate).exists():
            trim = max(1, 100 - len(str(suffix)) - 1)
            candidate = f'{base[:trim].rstrip("-_")}-{suffix}'
            suffix += 1
        return candidate
    
    def clean(self):
        super().clean()
        raw = (self.slug or '').strip()
        if raw:
            cleaned = slugify(raw)[:100]
            if not cleaned:
                raise ValidationError({'slug': _('Enter a valid URL slug.')})
            if cleaned in RESERVED_TREE_SLUGS:
                raise ValidationError({'slug': _('"%s" is a reserved URL path and cannot be used as a tree slug.') % cleaned})
            self.slug = cleaned
    
    @classmethod
    def invalidate_slug_cache(cls):
        cls._slug_by_id_cache = None

    @classmethod
    def slug_for_id(cls, tree_id):
        cache = cls._slug_by_id_cache
        if cache is None:
            cache = dict(cls.objects.values_list('id', 'slug'))
            cls._slug_by_id_cache = cache
        slug = cache.get(tree_id)
        if slug is None:
            cache = dict(cls.objects.values_list('id', 'slug'))
            cls._slug_by_id_cache = cache
            slug = cache[tree_id]
        return slug

    def save(self, *args, **kwargs):
        if not self.slug or self.slug.strip() in RESERVED_TREE_SLUGS:
            self.slug = self._generate_unique_slug()
        super().save(*args, **kwargs)
        self.invalidate_slug_cache()

    def delete(self, *args, **kwargs):
        res = super().delete(*args, **kwargs)
        self.invalidate_slug_cache()
        return res
    
    def get_absolute_url(self):
        return reverse('trees:tree.detail', args=[
                self.slug,
            ]
        )
    
    def get_people_url(self):
        return reverse('trees:person.index', args=[
                self.slug,
            ]
        )
    
    def get_fan_url(self):
        return reverse('trees:tree.fan', args=[
                self.slug,
            ]
        )
    
    def get_hourglass_url(self):
        return reverse('trees:tree.hourglass', args=[
                self.slug,
            ]
        )
    
    def get_descendants_url(self):
        return reverse('trees:tree.descendants', args=[
                self.slug,
            ]
        )
    
    def get_timeline_url(self):
        return reverse('trees:tree.timeline', args=[
                self.slug,
            ]
        )
    
    def get_completeness_url(self):
        return reverse('trees:tree.completeness', args=[
                self.slug,
            ]
        )
    
    def get_origin_flow_url(self):
        return reverse('trees:tree.origin_flow', args=[
                self.slug,
            ]
        )
    
    def get_evidence_url(self):
        return reverse('trees:tree.evidence', args=[
                self.slug,
            ]
        )
    
    def get_migrations_url(self):
        return reverse('trees:tree.migrations', args=[
                self.slug,
            ]
        )
    
    def get_map_url(self):
        return reverse('trees:tree.map', args=[
                self.slug,
            ]
        )
    
    def get_time_machine_url(self):
        return reverse('trees:tree.time_machine', args=[
                self.slug,
            ]
        )
    
    def get_stripes_url(self):
        return reverse('trees:tree.stripes', args=[
                self.slug,
            ]
        )
    
    def get_constellation_url(self):
        return reverse('trees:tree.constellation', args=[
                self.slug,
            ]
        )
    
    def get_places_url(self):
        return reverse('trees:place.index', args=[
                self.slug,
            ]
        )
    
    def get_relation_url(self):
        return reverse('trees:tree.relation', args=[
                self.slug,
            ]
        )
    
    def get_audit_url(self):
        return reverse('trees:tree.audit', args=[
                self.slug,
            ]
        )
    
    def get_access_url(self):
        return reverse('trees:tree.access', args=[
                self.slug,
            ]
        )
    
    @property
    def visibility_label(self):
        return Visibility(self.visibility).label
    
    @property
    def root_scope_label(self):
        return RootScope(self.root_scope).label
    
    def update_person_visibility(self):
        """Apply root_scope visibility rules across all people in this tree."""
        from .subtree import classify_tree_scope
        from .search import is_search_indexing_suspended, rebuild_search_index

        if not self.root_person_id or self.root_scope == RootScope.ALL:
            self.person_set.all().update(visibility=Visibility.PUBLIC)
        else:
            included_ids, excluded_ids = classify_tree_scope(self, self.root_person, self.root_scope)
            with transaction.atomic():
                if included_ids:
                    self.person_set.filter(id__in=included_ids).update(visibility=Visibility.PUBLIC)
                if excluded_ids:
                    self.person_set.filter(id__in=excluded_ids).update(visibility=Visibility.PRIVATE)
        if not is_search_indexing_suspended():
            rebuild_search_index(tree=self)
    
    def update_direct_ancestors(self):
        """Calculate direct_ancestor_index/level for ancestors of this tree's root_person."""
        self.person_set.all().update(direct_ancestor_index=None, direct_ancestor_level=None)
        if not self.root_person_id:
            return
        ancestors = self.root_person.get_ancestor_memberships(include_root=True)
        for member in ancestors:
            member.person.direct_ancestor_index = member.index
            member.person.direct_ancestor_level = member.level
        people = set(mem.person for mem in ancestors)
        self.person_set.all().bulk_update(people, ['direct_ancestor_index', 'direct_ancestor_level'])
    
    def find_person(self, given_name, family_name, birth_year=''):
        person = self.person_set.select_related(
            'gender',
        ).get(
            given_name__icontains=given_name,
            family_name__icontains=family_name,
            year_range__startswith=str(birth_year),
        )
        return person


class TreeAccess(Entity):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name='access_set')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tree_access_set')
    role = DomainEnumForeignKey(
        TreeAccessRole,
        on_delete=models.PROTECT,
        db_column='role_code',
        default='viewer',
        related_name='tree_access_set',
    )
    can_view_private = models.BooleanField(default=True)
    date_created = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'trees_tree_access'
        ordering = ('tree', 'role__sort_order', 'user__username')
        verbose_name_plural = 'tree accesses'
        constraints = [
            models.UniqueConstraint(
                fields=['tree', 'user'],
                name='unique_tree_access_tree_user',
            ),
        ]
    
    def clean(self):
        super().clean()
        if self.tree_id and self.user_id and self.tree.owner_id == self.user_id:
            raise ValidationError(_('The tree owner already has full access to this tree.'))
    
    def __str__(self):
        return f'{self.user} -> {self.tree} ({self.role_code})'


class Source(Entity):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name='source_set')
    source_type = DomainEnumForeignKey(SourceType, on_delete=models.PROTECT, db_column='source_type_code', default='other')
    name = models.CharField(max_length=300)
    date_text = models.CharField(max_length=100, null=True, blank=True)
    date = models.DateField(null=True, blank=True)
    location = models.CharField(max_length=300, null=True, blank=True)
    author = models.CharField(max_length=300, null=True, blank=True)
    repository = models.CharField(max_length=300, null=True, blank=True)
    call_number = models.CharField(max_length=200, null=True, blank=True)
    reference_url = models.URLField(max_length=500, null=True, blank=True)
    description = models.CharField(max_length=500, null=True, blank=True)
    notes = models.TextField(null=True, blank=True)
    date_created = models.DateTimeField(auto_now_add=True)
    date_modified = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'trees_source'
        ordering = ('name', 'date')
        indexes = [
            models.Index(fields=['tree', 'name']),
        ]
    
    def natural_key(self):
        return (self.id,)
    
    def __str__(self):
        return f'{self.name}'
    
    def get_absolute_url(self):
        return reverse('trees:source.detail', args=[_tree_slug_for(self), self.id])
    
    def get_change_url(self):
        return reverse('trees:source.change', args=[_tree_slug_for(self), self.id])
    
    def get_delete_url(self):
        return reverse('trees:source.delete', args=[_tree_slug_for(self), self.id])


class Citation(Entity):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name='citation_set')
    source = models.ForeignKey(Source, on_delete=models.CASCADE, related_name='citation_set')
    label = models.CharField(max_length=300, null=True, blank=True)
    locator = models.CharField(max_length=200, null=True, blank=True)
    date_text = models.CharField(max_length=100, null=True, blank=True)
    date = models.DateField(null=True, blank=True)
    reference_url = models.URLField(max_length=500, null=True, blank=True)
    notes = models.TextField(null=True, blank=True)
    external_key = models.CharField(max_length=255, null=True, blank=True)
    date_created = models.DateTimeField(auto_now_add=True)
    date_modified = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'trees_citation'
        ordering = ('source__name', 'date', 'id')
        constraints = [
            models.UniqueConstraint(
                fields=['tree', 'external_key'],
                condition=Q(external_key__isnull=False) & ~Q(external_key=''),
                name='unique_citation_tree_external_key',
            ),
        ]
        indexes = [
            models.Index(fields=['tree', 'source']),
        ]
    
    def clean(self):
        super().clean()
        if self.source_id and self.tree_id and self.source.tree_id != self.tree_id:
            raise ValidationError(_('Citation tree must match the source tree.'))
    
    def natural_key(self):
        return (self.id,)
    
    def __str__(self):
        if self.label:
            return self.label
        parts = [self.source.name]
        if self.locator:
            parts.append(self.locator)
        return ' — '.join(parts)
    
    @property
    def display_title(self):
        return self.label or self.source.name
    
    def get_absolute_url(self):
        return reverse('trees:citation.detail', args=[_tree_slug_for(self), self.id])
    
    def get_change_url(self):
        return reverse('trees:citation.change', args=[_tree_slug_for(self), self.id])
    
    def get_delete_url(self):
        return reverse('trees:citation.delete', args=[_tree_slug_for(self), self.id])


class Transcription(Entity):
    citation = models.ForeignKey(Citation, on_delete=models.CASCADE, related_name='transcription_set')
    language = DomainEnumForeignKey(Language, on_delete=models.PROTECT, db_column='language_code', default='de')
    transcription_type = DomainEnumForeignKey(TranscriptionType, on_delete=models.PROTECT, db_column='transcription_type_code', default='original')
    body_html = models.TextField()
    sort_order = models.SmallIntegerField(default=0)
    date_created = models.DateTimeField(auto_now_add=True)
    date_modified = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'trees_transcription'
        ordering = ('sort_order', 'language__sort_order', 'transcription_type__sort_order', 'id')
        constraints = [
            models.UniqueConstraint(
                fields=['citation', 'language', 'transcription_type'],
                name='unique_transcription_citation_lang_type',
            ),
        ]
    
    def clean(self):
        super().clean()
        self.body_html = sanitize_transcription_html(self.body_html)
    
    def save(self, *args, **kwargs):
        self.body_html = sanitize_transcription_html(self.body_html)
        super().save(*args, **kwargs)
    
    def __str__(self):
        return f'{self.citation} ({self.language_code} / {self.transcription_type_code})'
    
    def get_change_url(self):
        return reverse('trees:transcription.change', args=[_citation_tree_slug(self), self.id])
    
    def get_delete_url(self):
        return reverse('trees:transcription.delete', args=[_citation_tree_slug(self), self.id])


class CitationImage(Entity):
    citation = models.ForeignKey(Citation, on_delete=models.CASCADE, related_name='image_set')
    image = models.ImageField(upload_to='citations/')
    original_filename = models.CharField(max_length=300, null=True, blank=True)
    caption = models.CharField(max_length=300, null=True, blank=True)
    sort_order = models.SmallIntegerField(default=0)
    date_created = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'trees_citation_image'
        ordering = ('sort_order', 'id')
    
    def __str__(self):
        return self.caption or self.original_filename or f'Image #{self.id}'
    
    def get_change_url(self):
        return reverse('trees:citation_image.change', args=[_citation_tree_slug(self), self.id])
    
    def get_delete_url(self):
        return reverse('trees:citation_image.delete', args=[_citation_tree_slug(self), self.id])


TAG_SCOPE_SEP = '::'


class TagGroup(Entity):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name='tag_group_set')
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=120)
    prefix = models.SlugField(max_length=20, null=True, blank=True)
    is_exclusive = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=100)
    
    class Meta:
        db_table = 'trees_tag_group'
        ordering = ('sort_order', 'name')
        constraints = [
            models.UniqueConstraint(
                fields=['tree', 'slug'],
                name='unique_tag_group_tree_slug',
            ),
            models.UniqueConstraint(
                fields=['tree', 'prefix'],
                condition=Q(prefix__isnull=False) & ~Q(prefix=''),
                name='unique_tag_group_tree_prefix',
            ),
        ]
    
    def __str__(self):
        if self.prefix:
            return f'{self.name} ({self.prefix}{TAG_SCOPE_SEP}*)'
        return self.name
    
    def clean(self):
        super().clean()
        if self.prefix is not None:
            cleaned = self.prefix.strip().lower()
            if TAG_SCOPE_SEP in cleaned:
                raise ValidationError({'prefix': _('Prefix must not contain "%s".') % TAG_SCOPE_SEP})
            self.prefix = cleaned or None
        if not self.slug and self.name:
            self.slug = slugify(self.name)
    
    def format_tag_name(self, code):
        code = str(code).strip()
        if self.prefix:
            return f'{self.prefix}{TAG_SCOPE_SEP}{code}'
        return code
    
    def format_tag_slug(self, code):
        code = str(code).strip()
        if self.prefix:
            return slugify(f'{self.prefix}-{code}')
        return slugify(code)
    
    def get_fan_url(self):
        return f'{self.tree.get_fan_url()}?color=group:{self.slug}'
    
    def assign(self, person, tag):
        """Attach `tag` to `person`, replacing any existing tag in this group if exclusive."""
        if tag.group_id != self.id:
            raise ValidationError(_('Tag "%s" does not belong to group "%s".') % (tag.name, self.name))
        if person.tree_id != self.tree_id:
            raise ValidationError(_('Person and TagGroup must belong to the same tree.'))
        with transaction.atomic():
            if self.is_exclusive:
                TagMembership.objects.filter(
                    person=person,
                    tag__group_id=self.id,
                ).exclude(
                    tag_id=tag.id,
                ).delete()
            membership, _ = TagMembership.objects.get_or_create(person=person, tag=tag)
        return membership


class Tag(Entity):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name='tag_set')
    group = models.ForeignKey(TagGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='tag_set')
    atid = models.CharField(max_length=20)
    name = models.CharField(max_length=200, null=True, blank=True)
    label = models.CharField(max_length=100, null=True, blank=True)
    slug = models.SlugField(max_length=400, null=True, blank=True)
    
    class Meta:
        ordering = ('name',)
        constraints = [
            models.UniqueConstraint(fields=['tree', 'atid'], name='unique_tag_tree_atid'),
            models.UniqueConstraint(fields=['tree', 'name'], name='unique_tag_tree_name'),
            models.UniqueConstraint(fields=['tree', 'slug'], name='unique_tag_tree_slug'),
        ]
    
    def __str__(self):
        return f'{self.atid} {self.name}'
    
    @property
    def display_label(self):
        return self.label or self.name or ''
    
    def clean(self):
        super().clean()
        name = (self.name or '').strip()
        self.name = name or None
        if self.group_id and self.tree_id and self.group.tree_id != self.tree_id:
            raise ValidationError({'group': _('Tag and TagGroup must belong to the same tree.')})
        if self.group_id and self.group.prefix:
            expected_prefix = f'{self.group.prefix}{TAG_SCOPE_SEP}'
            if not name or not name.startswith(expected_prefix):
                raise ValidationError({
                    'name': _('Tags in "%(group)s" must start with "%(prefix)s".') % {
                        'group': self.group.name,
                        'prefix': expected_prefix,
                    },
                })
            suffix = name[len(expected_prefix):]
            if not suffix or TAG_SCOPE_SEP in suffix:
                raise ValidationError({
                    'name': _('Tag name "%(name)s" must have a non-empty value after "%(prefix)s" and no extra "%(sep)s".') % {
                        'name': name,
                        'prefix': expected_prefix,
                        'sep': TAG_SCOPE_SEP,
                    },
                })
        else:
            if name and TAG_SCOPE_SEP in name:
                raise ValidationError({
                    'name': _('"%s" is reserved for tags belonging to a prefixed TagGroup.') % TAG_SCOPE_SEP,
                })
        if not self.slug and name:
            self.slug = slugify(name.replace(TAG_SCOPE_SEP, '-'))
    
    def get_absolute_url(self):
        return reverse('trees:tag.detail', kwargs=dict(
            tree_slug=_tree_slug_for(self),
            tag_slug=self.slug,
        ))


class TagMembership(models.Model):
    person = models.ForeignKey('Person', on_delete=models.CASCADE, related_name='tag_membership_set')
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name='tag_membership_set')
    
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['person', 'tag'],
                name='unique_tag_membership_person_tag',
            ),
        ]
    
    def clean(self):
        super().clean()
        if self.person_id and self.tag_id:
            if self.person.tree_id != self.tag.tree_id:
                raise ValidationError(_('Person and Tag must belong to the same tree.'))
            group = self.tag.group
            if group and group.is_exclusive:
                conflict = TagMembership.objects.select_related('tag').filter(
                    person_id=self.person_id,
                    tag__group_id=group.id,
                ).exclude(
                    tag_id=self.tag_id,
                ).first()
                if conflict:
                    raise ValidationError(
                        _('%(person)s already has "%(existing)s" in exclusive group "%(group)s".') % {
                            'person': self.person,
                            'existing': conflict.tag.name,
                            'group': group.name,
                        }
                    )


class Person(Entity):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE)
    tag_set = models.ManyToManyField(
        Tag,
        through=TagMembership,
        # null=True, blank=True,
    )
    citation_set = models.ManyToManyField(
        Citation,
        through='PersonCitation',
        related_name='person_set',
    )
    
    atid = models.CharField(max_length=40, null=True, blank=True, db_index=True)
    gender = DomainEnumForeignKey(Gender, on_delete=models.PROTECT, db_column='gender_code')
    status = DomainEnumForeignKey(Status, on_delete=models.PROTECT, db_column='status_code', default='deceased')
    given_name = models.CharField(max_length=70, null=True, blank=True)
    family_name = models.CharField(max_length=70, null=True, blank=True)
    suffix = models.CharField(max_length=30, null=True, blank=True)
    year_range = models.CharField(max_length=10)
    birth_date = models.DateField(null=True, blank=True)
    death_date = models.DateField(null=True, blank=True)
    # set to PRIVATE for people excluded by root_scope (or marked private manually)
    visibility = models.SmallIntegerField(choices=Visibility.choices, default=Visibility.PUBLIC)
    direct_ancestor_index = models.IntegerField(default=None, null=True, blank=True)
    direct_ancestor_level = models.IntegerField(default=None, null=True, blank=True)
    
    class Meta:
        # ordering = ('family_name', 'given_name',) # NOO. this breaks sqlite django-cte queries. not important anyway. can manually specify
        # unique_together = [['first_name', 'last_name']]
        verbose_name_plural = "people"
    
    def __str__(self):
        # return f'<Person({self.gender_code}) {self.given_name} /{self.family_name}/ ({self.year_range})>'
        return '/{fam}/ {giv} ({yrs}) ({gen})'.format(
            fam=self.family_name or '', # _('Unknown'),
            giv=self.given_name or '', # _('Unknown'),
            yrs=self.year_range,
            gen=self.gender_symbol,
        )
    
    def natural_key(self):
        return (self.id,)
    
    def get_absolute_url(self):
        return reverse('trees:person.detail', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_change_url(self):
        return reverse('trees:person.change', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_tafel_url(self):
        return reverse('trees:person.tafel', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_mini_tree_url(self):
        return reverse('trees:person.mini_tree', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_fan_url(self):
        return reverse('trees:person.fan', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_hourglass_url(self):
        return reverse('trees:person.hourglass', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_descendants_url(self):
        return reverse('trees:person.descendants', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_timeline_url(self):
        return reverse('trees:person.timeline', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_completeness_url(self):
        return reverse('trees:person.completeness', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_origin_flow_url(self):
        return reverse('trees:person.origin_flow', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_evidence_url(self):
        return reverse('trees:person.evidence', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_migrations_url(self):
        return reverse('trees:person.migrations', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_map_url(self):
        return reverse('trees:person.map', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_time_machine_url(self):
        return reverse('trees:person.time_machine', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_stripes_url(self):
        return reverse('trees:person.stripes', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_constellation_url(self):
        return reverse('trees:person.constellation', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    @property
    def visible_emoji(self):
        res = ''
        # if settings.DEBUG:
            # res = '✅' if Visibility.PUBLIC == self.visibility else '❌'
        return res
    
    @property
    def ancestor_emoji(self):
        res = ''
        # res = f'⭐️{self.direct_ancestor_level}' if self.direct_ancestor_level and self.direct_ancestor_level > 0 else ''
        return res
    
    @property
    def name(self):
        return '{giv} {fam} {anc} {vis}'.format(
            giv=self.given_name or '', # _('Unknown'),
            fam=self.family_name or '', # _('Unknown'),
            anc=self.ancestor_emoji,
            vis=self.visible_emoji,
        )
    
    @property
    def title(self):
        return '{giv} {fam} {anc} {vis} ({yrs})'.format(
            giv=self.given_name or '', # _('Unknown'),
            fam=self.family_name or '', # _('Unknown'),
            anc=self.ancestor_emoji,
            vis=self.visible_emoji,
            yrs=self.year_range,
        )
    
    @property
    def tafel_repr(self):
        # return '{given} {family}{suffix}, {anc} {viz} ({years})'.format(
        return '{giv} {fam}{suf}, {viz} ({yrs})'.format(
            giv=self.given_name,
            fam=(self.family_name or '').upper(),
            suf=f', {self.suffix}' if self.suffix else '',
            # anc=self.ancestor_emoji,
            viz=self.visible_emoji,
            yrs=self.year_range,
        )
    
    def update_year_range(self):
        self.year_range = '{birth_year}-{death_year}'.format(
            birth_year=self.birth_date.year if self.birth_date else '?',
            death_year=self.death_date.year if self.death_date else '?',
        )
        # don't save
        
    @property
    def safe_suffix(self):
        return self.suffix if self.suffix else ''
    
    @property
    def is_male(self):
        return self.gender_code == 'male'
    
    @property
    def is_female(self):
        return self.gender_code == 'female'
    
    @property
    def is_unknown(self):
        return self.gender_code == 'unknown'
    
    @property
    def gender_symbol(self):
        return {'male': '♂', 'female': '♀', 'unknown': '?'}[self.gender_code]
    
    @property
    def gender_emoji(self):
        return {'male': '👨', 'female': '👩', 'unknown': '?'}[self.gender_code]
    
    def get_tree_span_to(self, person, *, lhs_level_offset=0, lhs_gender_override=None):
        return TreeSpan(
            lhs_person=self,
            rhs_person=person,
            lhs_level_offset=lhs_level_offset,
            lhs_gender_override=lhs_gender_override,
        )
    
    def get_tree_span_to_me(self):
        return TreeSpan(
            lhs_person=self.tree.me_person,
            rhs_person=self,
        )
    
    # def old_ahnentafel(self):
    #     def get_parent(child, role_code):
    #         try:
    #             membership_for_parent = FamilyMembership.objects.select_related(
    #                 'person__gender',
    #             ).annotate(
    #                 same_family=Exists(
    #                     # membership_for_child =
    #                     FamilyMembership.objects.filter(
    #                         person=child,
    #                         family_id=OuterRef('family_id'),
    #                         relationship_type_code='biological',
    #                         role_code='child',
    #                         priority=0,
    #                     ),
    #                 ),
    #             ).filter(
    #                 same_family=True,
    #                 relationship_type_code='biological',
    #                 role_code=role_code,
    #                 priority=0,
    #             )[0]
    #             parent = membership_for_parent.person
    #         except Exception as ex:
    #             parent = None
    #         return parent
    #
    #     def _do_person(tab, p, idx):
    #         tab[idx] = p
    #         fatherIdx = idx * 2
    #         father = get_parent(p, 'father')
    #         if father and father.given_name and father.family_name:
    #             tab[fatherIdx] = father
    #             _do_person(tab, father, fatherIdx)
    #         mother = get_parent(p, 'mother')
    #         if mother and mother.given_name and mother.family_name:
    #             motherIdx = fatherIdx + 1
    #             tab[motherIdx] = mother
    #             _do_person(tab, mother, motherIdx)
    #
    #     tab = {}
    #     _do_person(tab, self, 1)
    #     return tab
    #
    # def old_ahnentafel_list(self):
    #     tab = self.ahnentafel()
    #     assert len(tab)
    #     res = [{'index': key, 'person': tab[key]} for key in tab]
    #     res.sort(key=lambda pair: pair['index'])
    #     return res
    
    def ahnentafel_dict(self, fetch_tags=True):
        mems = self.ahnentafel_list(include_root=True, fetch_tags=fetch_tags)
        tab = OrderedDict()
        for mem in mems:
            tab[mem.id] = mem
        return tab, mems
    
    def ahnentafel_list(self, include_root=False, fetch_tags=True):
        memberships = self.get_ancestor_memberships(include_root=include_root, fetch_tags=fetch_tags)
        
        # find sides
        for count, mem in enumerate(memberships, start=1):
            if 1 == mem.index:
                side = 'none'
            else:
                bits = count_bits(mem.index)
                generation_min_idx = (1 << (bits-1))
                generation_mid_idx = generation_min_idx + (generation_min_idx >> 1)
                # generation_mid_idx = ((2**mem.level) - (2**(mem.level-2)))
                side = 'father' if mem.index < generation_mid_idx else 'mother'
            setattr(mem, 'side', side)
            setattr(mem, 'count', count)
        
        return memberships
    
    def get_ancestor_memberships(self, include_root=False, fetch_tags=True):
        # https://dimagi.github.io/django-cte/
        def make_list_item_cte(cte):
            return FamilyMembership.objects.filter(
                # non-recursive: get root node (main person)
                person=self,
                person__tree=self.tree, # redundant
                role_code='child',
                relationship_type_code='biological',
            ).values(
                'id',
                'person_id',
                'family_id',
                tree_id=F('person__tree_id'),
                index=Value(1, output_field=models.IntegerField()),
                level=Value(0, output_field=models.IntegerField()),
            ).union(
                # recursive union: get ancestors
                cte.join(
                    FamilyMembership.objects.annotate(
                        is_parent=Exists(
                            FamilyMembership.objects.filter(
                                person_id=OuterRef('person_id'),
                                role_code__in=('father', 'mother'),
                                family_id=cte.col.family_id, # outer link
                            ),
                        ),
                        parent_index=cte.col.index,
                        parent_level=ExpressionWrapper(cte.col.level, output_field=models.IntegerField()),
                    ),
                    person__tree_id=cte.col.tree_id, # redundant
                    role_code='child',
                    relationship_type_code='biological',
                    is_parent=True,
                ).filter(
                    parent_level__lt=40,
                ).values(
                    'id',
                    'person_id',
                    'family_id',
                    tree_id=F('person__tree_id'),
                    index=F('parent_index') * 2 + F('person__gender__tafel_index_addend'),
                    level=F('parent_level') + 1,
                ),
                all=False,
            )
        
        cte = CTE.recursive(make_list_item_cte)
        select_qs = cte.join(
            FamilyMembership,
            id=cte.col.id,
        ).annotate(
            index=cte.col.index,
            level=cte.col.level,
            # person__direct_ancestor_index=cte.col.level,
            # person__direct_ancestor_level=cte.col.level,
        ).select_related(
            'person__tree',
            'person__gender',
            'family',
            'role',
        )
        if fetch_tags:
            select_qs = select_qs.prefetch_related(
                Prefetch(
                    'person__tag_set',
                    to_attr='tags',
                    queryset=Tag.objects.order_by(
                        OB('name'),
                    ),
                ),
            )
        memberships = with_cte(
            cte,
            select=select_qs.order_by(
                OB('index'),
            ),
        )
        if not include_root:
            memberships = memberships[1:]
        return memberships
    
    def get_descendants(self, include_root=False):
        # problem: this only fetches descendants with marriages or kids (families of their own) but not leaf nodes.
        def make_list_item_cte(cte):
            return Person.objects.filter(
                # non-recursive: get root node (main person)
                id=self.id,
                tree=self.tree, # redundant
            ).values(
                'id',
                'tree_id',
                # index=Value(1, output_field=models.IntegerField()),
                level=Value(0, output_field=models.IntegerField()),
            ).union(
                # recursive union: get descendants
                cte.join(
                    Person.objects.annotate(
                        is_child=Exists(
                            Family.objects.annotate(
                                child_id=OuterRef('id'), # nested outer ref
                                parent_id=cte.col.id, # outer link
                            ).annotate(
                                # connect to older gen
                                parent_match=Exists(FamilyMembership.objects.filter(
                                    family_id=OuterRef('id'),
                                    person_id=OuterRef('parent_id'), # nested outer ref
                                    role_code__in=('father', 'mother'),
                                )),
                                # connect to younger gen
                                child_match=Exists(FamilyMembership.objects.filter(
                                    family_id=OuterRef('id'),
                                    person_id=OuterRef('child_id'), # nested outer ref
                                    role_code='child',
                                )),
                            ).filter(
                                parent_match=True,
                                child_match=True,
                            ),
                        ),
                        # child_index=cte.col.index,
                        child_level=cte.col.level,
                    ),
                    tree_id=cte.col.tree_id, # redundant
                    is_child=True,
                ).values(
                    'id',
                    'tree_id',
                    level=F('child_level') + 1,
                ),
                all=False,
            )
        
        cte = CTE.recursive(make_list_item_cte)
        select = cte.join(
            Person,
            id=cte.col.id,
        ).annotate(
            # index=cte.col.index,
            level=cte.col.level,
        )
        if not include_root:
            select = select.exclude(id=self.id)
        people = with_cte(
            cte, 
            select=select.select_related(
                'tree',
                'gender',
            ).prefetch_related(
                Prefetch(
                    'tag_set',
                    to_attr='tags',
                    queryset=Tag.objects.order_by(
                        OB('name'),
                    ),
                ),
            ).order_by(
                # OB('level'),
                OB('birth_date'),
                OB('family_name'),
                OB('given_name'),
            ),
        )
        return people


class Family(Entity):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE)
    person_set = models.ManyToManyField(
        Person,
        through='FamilyMembership',
        # through_fields=('panel', 'official'),
    )
    
    class Meta:
        verbose_name_plural = "families"
        # ordering = ('start_date', 'end_date',)
        # unique_together = [['first_name', 'last_name']]
    
    def natural_key(self):
        return (self.id,)
    
    def get_absolute_url(self):
        return reverse('trees:family.detail', kwargs=dict(
                tree_slug=_tree_slug_for(self),
                family_id=self.id,
            )
        )
    
    def get_delete_url(self):
        return reverse('trees:family.delete', kwargs=dict(
                tree_slug=_tree_slug_for(self),
                family_id=self.id,
            )
        )
    
    def __str__(self):
        return self.name

    @property
    def name(self):
        parents = getattr(self, 'parents', None)
        if parents is None:
            memberships = getattr(self, 'memberships', None)
            if memberships is not None:
                parents = [m for m in memberships if m.role_code in ('father', 'mother')]
        if parents is not None:
            names = [m.person.name.strip() for m in parents if getattr(m, 'person', None)]
            if names:
                return ' & '.join(names)
        if self.id:
            parent_mems = (
                self.family_membership_set
                .filter(role_code__in=('father', 'mother'))
                .select_related('person')
                .order_by(OB('role__sort_order'))
            )
            names = [m.person.name.strip() for m in parent_mems if m.person]
            if names:
                return ' & '.join(names)
            return f'Family #{self.id}'
        return 'Family'


class FamilyMembership(Entity):
    # every person had a 'child' family_membership. if the parents are unknown (brick walls), there is no family pointer
    family = models.ForeignKey(Family, on_delete=models.CASCADE, related_name='family_membership_set', null=True, blank=True)
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='family_membership_set')
    role = DomainEnumForeignKey(Role, on_delete=models.PROTECT, db_column='role_code')
    relationship_type = DomainEnumForeignKey(RelationshipType, on_delete=models.PROTECT, db_column='relationship_type_code')
    priority = models.SmallIntegerField(default=0)
    
    class Meta:
        db_table = 'trees_family_membership'
        # ordering = ('role__sort_order', 'priority',) # NOO. this breaks sqlite django-cte queries. not important anyway. can manually specify
        unique_together = [
            # in a given family, only one person can fill each role
            # ['family', 'role'],
            # a given person may only fill one role in a family
            ['family', 'person'],
            # a given person may only have one primary family (parents). not true. can have multiple spouses
            # ['person', 'relationship_type', 'priority']
        ]
        indexes = [
            models.Index(fields=['family', 'role']),
            models.Index(fields=['person', 'role']),
        ]
    
    def __str__(self):
        return f'{self.role}: {self.person}'
    
    @property
    def is_preferred(self):
        return 0 == self.priority
    
    @property
    def is_alternate(self):
        return self.priority > 0


class PlacePrecision(models.TextChoices):
    EXACT   = 'exact',   _('Exact')
    VILLAGE = 'village', _('Village / Town')
    CITY    = 'city',    _('City')
    COUNTY  = 'county',  _('County / District')
    REGION  = 'region',  _('Region / State')
    COUNTRY = 'country', _('Country')
    UNKNOWN = 'unknown', _('Unknown')


class Place(Entity):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name='place_set')
    name = models.CharField(max_length=300)
    canonical_key = models.CharField(max_length=300, db_index=True)
    locality = models.CharField(max_length=120, blank=True, default='')
    county = models.CharField(max_length=120, blank=True, default='')
    region = models.CharField(max_length=120, blank=True, default='')
    country = models.CharField(max_length=120, blank=True, default='')
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    precision = models.CharField(max_length=16, choices=PlacePrecision.choices, default=PlacePrecision.UNKNOWN)
    geocode_source = models.CharField(max_length=32, blank=True, default='')
    gov_id = models.CharField(max_length=64, blank=True, default='')
    notes = models.TextField(blank=True, default='')
    date_created = models.DateTimeField(auto_now_add=True)
    date_modified = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'trees_place'
        ordering = ('country', 'region', 'locality', 'name')
        constraints = [
            models.UniqueConstraint(
                fields=['tree', 'canonical_key'],
                name='unique_place_tree_canonical_key',
            ),
        ]
        indexes = [
            models.Index(fields=['tree', 'country', 'region']),
        ]

    def __str__(self):
        return self.name

    @property
    def has_coords(self):
        return self.latitude is not None and self.longitude is not None

    @property
    def display_short(self):
        return self.locality or self.county or self.region or self.country or self.name

    def get_absolute_url(self):
        return reverse('trees:location.detail', args=[_tree_slug_for(self), self.name])

    def get_change_url(self):
        return reverse('trees:place.change', args=[_tree_slug_for(self), self.id])

    def get_map_url(self):
        return f'{reverse("trees:tree.map", args=[_tree_slug_for(self)])}?place={self.id}'


class Event(Entity):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name='event_set')
    event_type = DomainEnumForeignKey(EventType, on_delete=models.PROTECT, db_column='event_type_code')
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='event_set', null=True, blank=True)
    family = models.ForeignKey(Family, on_delete=models.CASCADE, related_name='event_set', null=True, blank=True)
    place = models.ForeignKey(Place, on_delete=models.SET_NULL, null=True, blank=True, related_name='event_set')
    citation_set = models.ManyToManyField(
        Citation,
        through='EventCitation',
        related_name='event_set',
    )
    date_text = models.CharField(max_length=100, null=True, blank=True)
    date = models.DateField(null=True, blank=True)
    location = models.CharField(max_length=300, null=True, blank=True)
    description = models.CharField(max_length=500, null=True, blank=True)
    priority = models.SmallIntegerField(default=0)
    
    class Meta:
        db_table = 'trees_event'
        ordering = ('date', 'event_type__sort_order')
        constraints = [
            models.CheckConstraint(
                condition=(
                    (Q(person__isnull=False) & Q(family__isnull=True)) |
                    (Q(person__isnull=True) & Q(family__isnull=False))
                ),
                name='event_exactly_one_subject',
            ),
        ]
        indexes = [
            models.Index(fields=['tree', 'date']),
            models.Index(fields=['tree', 'location']),
        ]
    
    def clean(self):
        super().clean()
        has_person = self.person_id is not None
        has_family = self.family_id is not None
        if has_person == has_family:
            raise ValidationError(_('An event must belong to either a person or a family, not both or neither.'))
        if self.event_type_code:
            event_type = self.event_type
            if event_type.category == EventType.Category.PERSON and not has_person:
                raise ValidationError(_('Person event types must belong to a person.'))
            if event_type.category == EventType.Category.FAMILY and not has_family:
                raise ValidationError(_('Family event types must belong to a family.'))
        if has_person and self.tree_id and self.person.tree_id != self.tree_id:
            raise ValidationError(_('Event tree must match the person tree.'))
        if has_family and self.tree_id and self.family.tree_id != self.tree_id:
            raise ValidationError(_('Event tree must match the family tree.'))
    
    def natural_key(self):
        return (self.id,)
    
    def __str__(self):
        return f'{self.event_type_code} {self.date_text}'
    
    def get_absolute_url(self):
        return reverse('trees:event.detail', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_change_url(self):
        return reverse('trees:event.change', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    def get_delete_url(self):
        return reverse('trees:event.delete', args=[
                _tree_slug_for(self),
                self.id,
            ]
        )
    
    @property
    def subject_url(self):
        if self.is_person_event:
            return self.person.get_absolute_url()
        return self.family.get_absolute_url()
    
    @property
    def name(self):
        return '{alt}{type}: {date} {loc}'.format(
            type=self.event_type.name,
            date=self.date_text,
            loc=f': {self.location}' if self.location else '',
            alt=f'(Alt) ' if self.priority > 0 else '',
        )
    
    @property
    def is_alternate(self):
        return self.priority > 0
    
    @property
    def is_person_event(self):
        return self.person_id is not None
    
    @property
    def is_family_event(self):
        return self.family_id is not None


class _CitationLink(Entity):
    evidence_type = DomainEnumForeignKey(EvidenceType, on_delete=models.PROTECT, db_column='evidence_type_code', default='primary')
    confidence = DomainEnumForeignKey(ConfidenceLevel, on_delete=models.PROTECT, db_column='confidence_code', default='high')
    notes = models.TextField(null=True, blank=True)
    date_created = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        abstract = True


class EventCitation(_CitationLink):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='event_citation_set')
    citation = models.ForeignKey(Citation, on_delete=models.CASCADE, related_name='event_citation_set')
    excerpt = models.TextField(null=True, blank=True)
    sort_order = models.SmallIntegerField(default=0)
    
    class Meta:
        db_table = 'trees_event_citation'
        ordering = ('sort_order', 'id')
        constraints = [
            models.UniqueConstraint(
                fields=['event', 'citation'],
                name='unique_event_citation',
            ),
        ]
    
    def clean(self):
        super().clean()
        if self.event_id and self.citation_id and self.event.tree_id != self.citation.tree_id:
            raise ValidationError(_('Event and citation must belong to the same tree.'))
    
    def __str__(self):
        return f'{self.event} ← {self.citation}'
    
    def get_change_url(self):
        return reverse('trees:event_citation.change', args=[_citation_tree_slug(self), self.id])
    
    def get_delete_url(self):
        return reverse('trees:event_citation.delete', args=[_citation_tree_slug(self), self.id])


class PersonCitation(_CitationLink):
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='person_citation_set')
    citation = models.ForeignKey(Citation, on_delete=models.CASCADE, related_name='person_citation_set')
    citation_role = DomainEnumForeignKey(CitationRole, on_delete=models.PROTECT, db_column='citation_role_code', default='subject')
    page_locator = models.CharField(max_length=200, null=True, blank=True)
    sort_order = models.SmallIntegerField(default=0)
    
    class Meta:
        db_table = 'trees_person_citation'
        ordering = ('sort_order', 'id')
        constraints = [
            models.UniqueConstraint(
                fields=['person', 'citation', 'citation_role'],
                name='unique_person_citation_role',
            ),
        ]
    
    def clean(self):
        super().clean()
        if self.person_id and self.citation_id and self.person.tree_id != self.citation.tree_id:
            raise ValidationError(_('Person and citation must belong to the same tree.'))
    
    def __str__(self):
        return f'{self.person} ({self.citation_role_code}) ← {self.citation}'
    
    def get_change_url(self):
        return reverse('trees:person_citation.change', args=[_citation_tree_slug(self), self.id])
    
    def get_delete_url(self):
        return reverse('trees:person_citation.delete', args=[_citation_tree_slug(self), self.id])


class MapBasemap(models.TextChoices):
    ARCHIVAL         = 'archival',         _('Archival Map')
    HISTORICAL_ATLAS = 'historical_atlas', _('Historical Atlas (1871\u20131918)')
    OSM              = 'osm',              _('OpenStreetMap')
    TOPO             = 'topo',             _('Topographic')
    OFFLINE          = 'offline',          _('Offline Vector')


class Website(models.Model):
    code = models.CharField(max_length=200, null=False, blank=False, unique=True)
    title = models.CharField(max_length=100, null=False, blank=False)
    subtitle = models.CharField(max_length=200, default='', blank=True)
    copyright = models.CharField(default='', max_length=100, null=False, blank=True)
    head_html = models.TextField(default='', null=False, blank=True)
    primary_tree = models.ForeignKey(
        'Tree',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='primary_website_set',
    )
    home_page = models.ForeignKey(
        'Page',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='home_website_set',
    )
    require_login = models.BooleanField(default=False)
    default_basemap = models.CharField(
        max_length=24,
        choices=MapBasemap.choices,
        default=MapBasemap.ARCHIVAL,
    )
    contact_name = models.CharField(max_length=150, blank=True, default='')
    contact_bio = models.TextField(blank=True, default='')
    contact_email = models.EmailField(max_length=254, blank=True, default='')
    
    class Status(models.IntegerChoices):
        READY =   0, _('Ready')
        BUSY  =   1, _('Busy')
    status = models.SmallIntegerField(choices=Status.choices, default=Status.READY)
    
    def __str__(self):
        return self.title
    
    @property
    def busy(self):
        return self.status == Website.Status.BUSY
    
    @classmethod
    def get_active(cls):
        return cls.objects.select_related('primary_tree', 'home_page').order_by('id').first()


class Page(Entity):
    website = models.ForeignKey(Website, on_delete=models.CASCADE, related_name='page_set')
    tree = models.ForeignKey(Tree, on_delete=models.SET_NULL, null=True, blank=True, related_name='page_set')
    slug = models.SlugField(max_length=120)
    title = models.CharField(max_length=200)
    short_title = models.CharField(max_length=60, blank=True, default='')
    summary = models.CharField(max_length=400, blank=True, default='')
    preview_html = models.TextField(blank=True, default='')
    body_html = models.TextField(blank=True, default='')
    pub_date = models.DateField(null=True, blank=True)
    visibility = models.SmallIntegerField(choices=Visibility.choices, default=Visibility.PUBLIC)
    show_in_footer = models.BooleanField(default=False)
    show_gallery = models.BooleanField(default=False)
    sort_order = models.IntegerField(default=100)
    related_people = models.ManyToManyField(Person, blank=True, related_name='page_set')
    date_created = models.DateTimeField(auto_now_add=True)
    date_modified = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'trees_page'
        ordering = ('sort_order', 'title')
        constraints = [
            models.UniqueConstraint(
                fields=['website', 'slug'],
                name='unique_page_website_slug',
            ),
        ]
    
    def __str__(self):
        return self.title
    
    @property
    def menu_label(self):
        return self.short_title or self.title
    
    @property
    def visibility_label(self):
        return Visibility(self.visibility).label
    
    def get_absolute_url(self):
        if self.website_id and self.website.home_page_id == self.id:
            return reverse('trees:home')
        return reverse('trees:page.detail', args=[self.slug])
    
    def get_change_url(self):
        return reverse('trees:page.change', args=[self.slug])
    
    def get_delete_url(self):
        return reverse('trees:page.delete', args=[self.slug])


class PageImage(Entity):
    IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.svg')

    website = models.ForeignKey(Website, on_delete=models.CASCADE, related_name='page_image_set')
    page = models.ForeignKey(Page, on_delete=models.SET_NULL, null=True, blank=True, related_name='image_set')
    slug = models.SlugField(max_length=120)
    image = models.FileField(upload_to='pages/')
    original_filename = models.CharField(max_length=300, null=True, blank=True)
    alt_text = models.CharField(max_length=300, blank=True, default='')
    caption = models.CharField(max_length=400, blank=True, default='')
    sort_order = models.SmallIntegerField(default=0)
    date_created = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'trees_page_image'
        ordering = ('sort_order', 'id')
        constraints = [
            models.UniqueConstraint(
                fields=['website', 'slug'],
                name='unique_page_image_website_slug',
            ),
        ]
    
    def __str__(self):
        return self.caption or self.alt_text or self.slug
    
    @property
    def is_image(self):
        name = (self.original_filename or getattr(self.image, 'name', '') or '').lower()
        return name.endswith(self.IMAGE_EXTENSIONS)
    
    def get_delete_url(self):
        return reverse('trees:page_image.delete', args=[self.id])


class MenuItemTarget(models.TextChoices):
    HOME         = 'home',         _('Home Page')
    PAGE         = 'page',         _('Custom Page')
    PAGE_INDEX   = 'page_index',   _('All Pages / Stories')
    TREE         = 'tree',         _('Tree Overview')
    PEOPLE       = 'people',       _('People')
    FAN          = 'fan',          _('Fan Chart')
    HOURGLASS    = 'hourglass',    _('Hourglass Chart')
    DESCENDANTS  = 'descendants',  _('Descendant Tree')
    TIMELINE      = 'timeline',      _('Lifespan Timeline')
    TIME_MACHINE  = 'time_machine',  _('Time Machine')
    STRIPES       = 'stripes',       _('Lineage Stripes')
    COMPLETENESS  = 'completeness',  _('Pedigree Completeness')
    ORIGIN_FLOW   = 'origin_flow',   _('Origin Flow (Sankey)')
    EVIDENCE      = 'evidence',      _('Evidence Heatmap')
    MIGRATIONS    = 'migrations',    _('Village Network')
    MAP           = 'map',           _('Ancestor Map')
    CONSTELLATION = 'constellation', _('Family Constellation')
    PLACES       = 'places',       _('Places')
    SEARCH       = 'search',       _('Tree Search')
    TAGS         = 'tags',         _('Tags')
    SOURCES      = 'sources',      _('Sources')
    CITATIONS    = 'citations',    _('Citations')
    CONTACT      = 'contact',      _('Contact Page')
    URL          = 'url',          _('Custom URL')
    DROPDOWN     = 'dropdown',     _('Dropdown Menu Header')


class MenuItem(Entity):
    website = models.ForeignKey(Website, on_delete=models.CASCADE, related_name='menu_item_set')
    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='children')
    label = models.CharField(max_length=80)
    target_type = models.CharField(max_length=20, choices=MenuItemTarget.choices, default=MenuItemTarget.PAGE)
    page = models.ForeignKey(Page, on_delete=models.SET_NULL, null=True, blank=True, related_name='menu_item_set')
    tree = models.ForeignKey(Tree, on_delete=models.SET_NULL, null=True, blank=True, related_name='menu_item_set')
    custom_url = models.CharField(max_length=300, blank=True, default='')
    sort_order = models.IntegerField(default=100)
    is_visible = models.BooleanField(default=True)
    open_in_new_tab = models.BooleanField(default=False)
    
    class Meta:
        db_table = 'trees_menu_item'
        ordering = ('sort_order', 'id')
    
    def __str__(self):
        if self.parent_id:
            return f'{self.parent.label} → {self.label}'
        return self.label
    
    def clean(self):
        super().clean()
        if self.parent_id:
            if self.parent_id == self.id:
                raise ValidationError({'parent': _('A menu item cannot be its own parent.')})
            if self.parent.parent_id is not None:
                raise ValidationError({'parent': _('Menu dropdowns can only be nested one level deep.')})
            if self.website_id and self.parent.website_id != self.website_id:
                raise ValidationError({'parent': _('Parent menu item must belong to the same website.')})
            if self.target_type == MenuItemTarget.DROPDOWN:
                raise ValidationError({'target_type': _('Nested dropdowns are not supported.')})
        if self.page_id and self.website_id and self.page.website_id != self.website_id:
            raise ValidationError({'page': _('Target page must belong to the same website.')})
    
    def resolve_url(self, default_tree=None):
        """Resolve this item's target URL, or None if unavailable/dropdown."""
        target_tree = self.tree or default_tree
        t = self.target_type
        if t == MenuItemTarget.DROPDOWN:
            return None
        if t == MenuItemTarget.HOME:
            return reverse('trees:home')
        if t == MenuItemTarget.PAGE:
            if not self.page_id:
                return None
            return self.page.get_absolute_url()
        if t == MenuItemTarget.PAGE_INDEX:
            return reverse('trees:page.index')
        if t == MenuItemTarget.TREE:
            return target_tree.get_absolute_url() if target_tree else None
        if t == MenuItemTarget.PEOPLE:
            return target_tree.get_people_url() if target_tree else None
        if t == MenuItemTarget.FAN:
            return target_tree.get_fan_url() if target_tree else None
        if t == MenuItemTarget.HOURGLASS:
            return target_tree.get_hourglass_url() if target_tree else None
        if t == MenuItemTarget.DESCENDANTS:
            return target_tree.get_descendants_url() if target_tree else None
        if t == MenuItemTarget.TIMELINE:
            return target_tree.get_timeline_url() if target_tree else None
        if t == MenuItemTarget.TIME_MACHINE:
            return target_tree.get_time_machine_url() if target_tree else None
        if t == MenuItemTarget.STRIPES:
            return target_tree.get_stripes_url() if target_tree else None
        if t == MenuItemTarget.COMPLETENESS:
            return target_tree.get_completeness_url() if target_tree else None
        if t == MenuItemTarget.ORIGIN_FLOW:
            return target_tree.get_origin_flow_url() if target_tree else None
        if t == MenuItemTarget.EVIDENCE:
            return target_tree.get_evidence_url() if target_tree else None
        if t == MenuItemTarget.MIGRATIONS:
            return target_tree.get_migrations_url() if target_tree else None
        if t == MenuItemTarget.MAP:
            return target_tree.get_map_url() if target_tree else None
        if t == MenuItemTarget.CONSTELLATION:
            return target_tree.get_constellation_url() if target_tree else None
        if t == MenuItemTarget.PLACES:
            return target_tree.get_places_url() if target_tree else None
        if t == MenuItemTarget.SEARCH:
            return reverse('trees:tree.search', args=[target_tree.slug]) if target_tree else None
        if t == MenuItemTarget.TAGS:
            return reverse('trees:tag.index', args=[target_tree.slug]) if target_tree else None
        if t == MenuItemTarget.SOURCES:
            return reverse('trees:source.index', args=[target_tree.slug]) if target_tree else None
        if t == MenuItemTarget.CITATIONS:
            return reverse('trees:citation.index', args=[target_tree.slug]) if target_tree else None
        if t == MenuItemTarget.CONTACT:
            return reverse('trees:contact')
        if t == MenuItemTarget.URL:
            return self.custom_url or None
        return None


class SearchEntityType(models.TextChoices):
    PERSON   = 'person',   _('Person')
    CITATION = 'citation', _('Citation')
    EVENT    = 'event',    _('Event')
    PLACE    = 'place',    _('Place')
    SOURCE   = 'source',   _('Source')
    PAGE     = 'page',     _('Story / Page')
    TAG      = 'tag',      _('Tag')


class SearchDocument(models.Model):
    tree = models.ForeignKey(
        Tree,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='search_document_set',
    )
    website = models.ForeignKey(
        Website,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='search_document_set',
    )
    entity_type = models.CharField(
        max_length=16,
        choices=SearchEntityType.choices,
        db_index=True,
    )
    object_id = models.BigIntegerField()
    visibility = models.SmallIntegerField(
        choices=Visibility.choices,
        default=Visibility.PUBLIC,
        db_index=True,
    )
    title = models.CharField(max_length=500, default='', blank=True)
    subtitle = models.CharField(max_length=500, default='', blank=True)
    body = models.TextField(default='', blank=True)
    folded_variants = models.TextField(default='', blank=True)
    year_min = models.SmallIntegerField(null=True, blank=True, db_index=True)
    year_max = models.SmallIntegerField(null=True, blank=True, db_index=True)
    language_codes = models.CharField(max_length=64, default='', blank=True)
    sort_date = models.DateField(null=True, blank=True)
    date_indexed = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'trees_search_document'
        constraints = [
            models.UniqueConstraint(
                fields=['entity_type', 'object_id'],
                name='unique_search_doc_entity_object',
            ),
        ]
        indexes = [
            models.Index(fields=['tree', 'entity_type', 'visibility']),
            models.Index(fields=['website', 'entity_type', 'visibility']),
        ]

    def __str__(self):
        return f'{self.entity_type}:{self.object_id} {self.title[:60]}'


class Relation(object):
    def __init__(self, other, mrca):
        super().__init__()
        self.other = other
        self.mrca = mrca


class _MrcaRef(object):
    """Lightweight MRCA reference carrying an effective generation level."""
    def __init__(self, person, level):
        self.person = person
        self.level = level


class _GenderPersonProxy(object):
    """Minimal proxy carrying a gender override for virtual-offset relation phrasing."""
    def __init__(self, gender):
        self.gender = gender
        self.gender_code = gender.code


class TreeSpan(object):
    def __init__(self, lhs_person, rhs_person, lhs_level_offset=0, lhs_gender_override=None):
        super().__init__()
        self.lhs_person = lhs_person
        self.rhs_person = rhs_person
        self.lhs_level_offset = int(lhs_level_offset or 0)
        self.lhs_gender_override = lhs_gender_override
        self.person = {
            'lhs': lhs_person,
            'rhs': rhs_person,
        }
        
        # find mrca
        lhs_tafel_tab, self.lhs_tafel = lhs_person.ahnentafel_dict(fetch_tags=False)
        rhs_tafel_tab, self.rhs_tafel = rhs_person.ahnentafel_dict(fetch_tags=False)
        
        # mrca is a membership
        self.lhs_mrca = None
        self.rhs_mrca = None
        self.mrca = {}
        
        self.mrca_person = None
        
        self.lhs_tafel_tab = {}
        self.rhs_tafel_tab = {}
        self.tafel_tab = {
            'lhs': self.lhs_tafel_tab,
            'rhs': self.rhs_tafel_tab,
        }
        self.path_from_mrca_to_lhs = []
        self.path_from_mrca_to_rhs = []
        self.path_from_mrca_to = {
            'lhs': self.path_from_mrca_to_lhs,
            'rhs': self.path_from_mrca_to_rhs,
        }
        self.relation_to_lhs = None
        self.relation_to_rhs = None
        self.relation_to = {
            'lhs': self.relation_to_lhs,
            'rhs': self.relation_to_rhs,
        }
        
        for mem_id in lhs_tafel_tab:
            if mem_id in rhs_tafel_tab:
                self.lhs_mrca = lhs_tafel_tab[mem_id]
                self.rhs_mrca = rhs_tafel_tab[mem_id]
                self.mrca_person = self.lhs_mrca.person
                break
        
        # fill out info
        if self.lhs_mrca:
            assert self.rhs_mrca
            self.mrca['lhs'] = self.lhs_mrca
            self.mrca['rhs'] = self.rhs_mrca
            
            self.lhs_tafel_tab = {mem.index: mem for mem in lhs_tafel_tab.values()}
            self.rhs_tafel_tab = {mem.index: mem for mem in rhs_tafel_tab.values()}
            self.tafel_tab = {
                'lhs': self.lhs_tafel_tab,
                'rhs': self.rhs_tafel_tab,
            }
            
            self.path_from_mrca_to_lhs = self._get_path(self.lhs_mrca, self.lhs_person, self.lhs_tafel_tab)
            self.path_from_mrca_to_rhs = self._get_path(self.rhs_mrca, self.rhs_person, self.rhs_tafel_tab)
            self.path_from_mrca_to = {
                'lhs': self.path_from_mrca_to_lhs,
                'rhs': self.path_from_mrca_to_rhs,
            }
            
            if self.lhs_level_offset > 0:
                effective_lhs_mrca = _MrcaRef(
                    person=self.lhs_mrca.person,
                    level=self.lhs_mrca.level + self.lhs_level_offset,
                )
                effective_rhs_mrca = _MrcaRef(
                    person=self.rhs_mrca.person,
                    level=self.rhs_mrca.level,
                )
                virtual_gender = lhs_gender_override or Gender.cached('unknown')
                virtual_lhs = _GenderPersonProxy(virtual_gender)
                self.relation_to_lhs = self._get_relation(
                    virtual_lhs, self.rhs_person, effective_lhs_mrca, effective_rhs_mrca
                )
                self.relation_to_rhs = self._get_relation(
                    self.rhs_person, virtual_lhs, effective_rhs_mrca, effective_lhs_mrca
                )
            else:
                self.relation_to_lhs = self._get_relation(
                    self.lhs_person, self.rhs_person, self.lhs_mrca, self.rhs_mrca
                )
                self.relation_to_rhs = self._get_relation(
                    self.rhs_person, self.lhs_person, self.rhs_mrca, self.lhs_mrca
                )
            self.relation_to = {
                'lhs': self.relation_to_lhs,
                'rhs': self.relation_to_rhs,
            }
    
    def _get_path(self, ancestor_membership, target_person, tafel_by_idx_tab):
        path = []
        while ancestor_membership.index > 1:
            assert ancestor_membership.index > 0
            path.append(ancestor_membership)
            next_idx = (ancestor_membership.index >> 1)
            ancestor_membership = tafel_by_idx_tab[next_idx]
        path.append(tafel_by_idx_tab[1])
        return path
    
    def _get_relation(self, lhs_person, rhs_person, lhs_mrca, rhs_mrca):
        mrca_relation_to_lhs = self.get_ancestor_description(lhs_mrca)
        
        if lhs_mrca.person == rhs_person:
            # direct ancestor
            rhs_relation_to_lhs = mrca_relation_to_lhs
        else:
            self.level_diff = lhs_mrca.level - rhs_mrca.level
            
            rhs_relation_to_lhs = ''
            if 0 == lhs_mrca.level:
                # my descendants
                rhs_relation_to_lhs = self.get_descendant_description(rhs_mrca, rhs_person)
            elif 1 == rhs_mrca.level:
                # brother/sister/aunt/uncle
                rhs_relation_to_lhs = self.get_sibling_description(rhs_person, self.level_diff)
            elif 1 == lhs_mrca.level:
                # niece/nephew
                rhs_relation_to_lhs = self.get_nephew_description(rhs_person, rhs_mrca, self.level_diff)
            else:
                # cousin
                if lhs_mrca.level > rhs_mrca.level:
                    person = lhs_person
                    mrca = rhs_mrca
                    level_diff = lhs_mrca.level - rhs_mrca.level
                else:
                    person = rhs_person
                    mrca = lhs_mrca
                    level_diff = rhs_mrca.level - lhs_mrca.level
                rhs_relation_to_lhs = self.get_cousin_description(person, mrca, level_diff)
        return Relation(
            other=rhs_relation_to_lhs,
            mrca=mrca_relation_to_lhs,
        )
    
    def get_sibling_description(self, rhs_person, level_diff):
        # sibling/aunt/uncle
        res = ''
        role_name = {
            'male': 'uncle',
            'female': 'aunt',
            'unknown': 'aunt/uncle',
        }[rhs_person.gender_code]
        if 0 == level_diff:
            res = rhs_person.gender.sibling_gender_name
        elif 1 == level_diff:
            res = role_name
        elif 2 == level_diff:
            res = f'grand{role_name}'
        elif 3 == level_diff:
            res = f'great-grand{role_name}'
        elif 4 == level_diff:
            res = f'2nd great-grand{role_name}'
        elif 5 == level_diff:
            res = f'3rd great-grand{role_name}'
        else:
            gen = level_diff - 2
            res = f'{gen}th great-grand{role_name}'
        return res
    
    def get_cousin_description(self, rhs_person, rhs_mrca, level_diff):
        # cousin
        removed = f' {abs(level_diff)}x removed' if abs(level_diff) > 0 else ''
        distance = ''
        if 2 == rhs_mrca.level:
            distance = '1st'
        elif 3 == rhs_mrca.level:
            distance = '2nd'
        elif 4 == rhs_mrca.level:
            distance = '3rd'
        else:
            distance = f'{rhs_mrca.level-1}th'
        res = f'{distance} cousin{removed}'
        return res
    
    def get_nephew_description(self, rhs_person, rhs_mrca, level_diff):
        # nehpew/niece
        level_diff = abs(level_diff)
        role_name = {
            'male': 'nephew',
            'female': 'niece',
            'unknown': 'niece/nephew',
        }[rhs_person.gender_code]
        if 1 == level_diff:
            res = role_name
        elif 2 == level_diff:
            res = f'grand{role_name}'
        elif 3 == level_diff:
            res = f'great-grand{role_name}'
        elif 4 == level_diff:
            res = f'2nd great-grand{role_name}'
        elif 5 == level_diff:
            res = f'3rd great-grand{role_name}'
        else:
            gen = level_diff - 2
            res = f'{gen}th great-grand{role_name}'
        return res
    
    def get_ancestor_description(self, membership):
        # mother/father/grandparents
        role_name = Role.cached(membership.person.gender.parent_role_code).name.lower()
        res = ''
        if 0 == membership.level:
            res = 'self'
        elif 1 == membership.level:
            res = role_name
        elif 2 == membership.level:
            res = f'grand{role_name}'
        elif 3 == membership.level:
            res = f'great-grand{role_name}'
        elif 4 == membership.level:
            res = f'2nd great-grand{role_name}'
        elif 5 == membership.level:
            res = f'3rd great-grand{role_name}'
        else:
            gen = membership.level - 2
            res = f'{gen}th great-grand{role_name}'
        return res
    
    def get_descendant_description(self, membership, rhs_person):
        # mother/father/grandparents
        role_name = rhs_person.gender.child_gender_name
        res = ''
        if 0 == membership.level:
            res = 'self'
        elif 1 == membership.level:
            res = role_name
        elif 2 == membership.level:
            res = f'grand{role_name}'
        elif 3 == membership.level:
            res = f'great-grand{role_name}'
        elif 4 == membership.level:
            res = f'2nd great-grand{role_name}'
        elif 5 == membership.level:
            res = f'3rd great-grand{role_name}'
        else:
            gen = membership.level - 2
            res = f'{gen}th great-grand{role_name}'
        return res
