from django.contrib import admin

from trees.models import *


class DomainEnumAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'short_name', 'sort_order')
    ordering = ('sort_order',)


for model_cls in (
    Gender,
    Status,
    Role,
    RelationshipType,
    EventType,
    SourceType,
    CitationRole,
    EvidenceType,
    ConfidenceLevel,
    Language,
    TranscriptionType,
    TreeAccessRole,
):
    admin.site.register(model_cls, DomainEnumAdmin)


class TreeAccessInline(admin.TabularInline):
    model = TreeAccess
    extra = 1
    autocomplete_fields = ()
    fields = ('user', 'role', 'can_view_private', 'date_created')
    readonly_fields = ('date_created',)


@admin.register(Tree)
class TreeAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'owner', 'visibility', 'root_person', 'root_scope', 'date_created', 'date_modified')
    list_filter = ('visibility', 'root_scope')
    search_fields = ['name', 'slug', 'owner__username']
    prepopulated_fields = {'slug': ('name',)}
    inlines = [TreeAccessInline]


@admin.register(TreeAccess)
class TreeAccessAdmin(admin.ModelAdmin):
    list_display = ('tree', 'user', 'role', 'can_view_private', 'date_created')
    list_filter = ('role', 'can_view_private')
    search_fields = ['tree__name', 'user__username']


@admin.register(Person)
class PersonAdmin(admin.ModelAdmin):
    list_display = ('given_name', 'family_name', 'birth_date', 'death_date')
    search_fields = ['given_name', 'family_name', 'birth_date', 'death_date']
    fieldsets = [
        ('Meta',       {'fields': ['given_name', 'family_name', 'birth_date', 'death_date']}),
    ]


@admin.register(Source)
class SourceAdmin(admin.ModelAdmin):
    list_display = ('name', 'source_type', 'tree', 'location', 'date_text')
    search_fields = ['name', 'location', 'author', 'repository']


@admin.register(Citation)
class CitationAdmin(admin.ModelAdmin):
    list_display = ('display_title', 'source', 'locator', 'date_text', 'external_key')
    search_fields = ['label', 'locator', 'external_key', 'source__name']


@admin.register(Transcription)
class TranscriptionAdmin(admin.ModelAdmin):
    list_display = ('citation', 'language', 'transcription_type', 'sort_order')


@admin.register(CitationImage)
class CitationImageAdmin(admin.ModelAdmin):
    list_display = ('citation', 'original_filename', 'caption', 'sort_order')


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ('event_type', 'date_text', 'location', 'person', 'family')
    search_fields = ['location', 'description']


class TagInline(admin.TabularInline):
    model = Tag
    extra = 1
    fields = ('atid', 'name', 'label', 'slug')


@admin.register(TagGroup)
class TagGroupAdmin(admin.ModelAdmin):
    list_display = ('name', 'prefix', 'slug', 'is_exclusive', 'sort_order', 'tree')
    list_filter = ('is_exclusive', 'tree')
    search_fields = ['name', 'prefix', 'slug']
    inlines = [TagInline]


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ('name', 'label', 'group', 'slug', 'tree')
    list_filter = ('group', 'tree')
    search_fields = ['name', 'label', 'slug', 'atid']


admin.site.register(EventCitation)
admin.site.register(PersonCitation)


@admin.register(Website)
class WebsiteAdmin(admin.ModelAdmin):
    list_display = ('code', 'title', 'primary_tree', 'home_page', 'require_login', 'status')
    list_filter = ('require_login', 'status')
    search_fields = ['code', 'title']


@admin.register(Page)
class PageAdmin(admin.ModelAdmin):
    list_display = ('title', 'slug', 'website', 'tree', 'pub_date', 'visibility', 'show_in_footer', 'show_gallery', 'sort_order')
    list_filter = ('website', 'visibility', 'show_in_footer', 'show_gallery')
    search_fields = ['title', 'slug', 'summary']
    prepopulated_fields = {'slug': ('title',)}


@admin.register(PageImage)
class PageImageAdmin(admin.ModelAdmin):
    list_display = ('slug', 'website', 'page', 'original_filename', 'sort_order')
    list_filter = ('website', 'page')
    search_fields = ['slug', 'alt_text', 'caption', 'original_filename']


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ('label', 'website', 'parent', 'target_type', 'page', 'tree', 'sort_order', 'is_visible')
    list_filter = ('website', 'target_type', 'is_visible')
    search_fields = ['label', 'custom_url']
