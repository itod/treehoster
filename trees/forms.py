import datetime

from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django.core.exceptions import ValidationError
from django.db.models import Q, Prefetch

from .models import *

from treehoster.utils import normalize_date_text, trees_parse_date


def make_date_field(required):
    return forms.DateField(
            input_formats=[
                # this are necessary for input parsing
                '%d %b %Y', 
                '%d %B %Y',
                '%b %Y', 
                '%B %Y',
                '%Y-%m-%d',
                '%Y-%m',
                '%Y',
            ],
            localize=True,
            required=required,
            widget=make_date_widget(),
        )


def make_relationship_type_field(autofocus=False):
    return forms.ModelChoiceField(
        label=_('Relationship Type'),
        queryset=RelationshipType.objects.all(),
        required=True,
        widget=make_relationship_type_widget(autofocus=autofocus),
    )


def make_event_type_field(autofocus=False, category=None):
    qs = EventType.objects.all()
    if category is not None:
        qs = qs.filter(category=category)
    return forms.ModelChoiceField(
        label=_('Event Type'),
        queryset=qs,
        required=True,
        widget=make_event_type_widget(autofocus=autofocus),
    )
# def make_person_event_type_field(autofocus=False):
#     return forms.ModelChoiceField(
#         label=_('Event Type'),
#         queryset=PersonEventType.objects.all(),
#         required=True,
#         widget=make_event_type_widget(autofocus=autofocus),
#     )
#
#
# def make_family_event_type_field(autofocus=False):
#     return forms.ModelChoiceField(
#         label=_('Event Type'),
#         queryset=FamilyEventType.objects.all(),
#         required=True,
#         widget=make_event_type_widget(autofocus=autofocus),
#     )


def make_role_field(autofocus=False):
    return forms.ModelChoiceField(
        label=_('Role'),
        queryset=Role.objects.all(),
        required=True,
        widget=make_role_widget(autofocus=autofocus),
    )


def make_gender_field(autofocus=False):
    return forms.ModelChoiceField(
        label=_('Gender'),
        queryset=Gender.objects.all(),
        required=True,
        widget=make_gender_widget(autofocus=autofocus),
    )


def make_person_field(tree, person_queryset=Person.objects, label='Person', autofocus=False, required=True):
    order_bys = (
        OB('family_name'),
        OB('given_name'),
        OB('birth_date'),
    )
    person_queryset = person_queryset.order_by(*order_bys)
    return forms.ModelChoiceField(
        label=_(label),
        queryset=person_queryset,
        required=required,
        widget=make_person_widget(autofocus=autofocus),
    )


def make_alternate_field(autofocus=False):
    return forms.BooleanField(
        label=_('Alternate?'),
        required=False,
        widget=forms.widgets.CheckboxInput(),
    )


def make_person_widget(autofocus=False):
    return forms.widgets.Select(
        attrs={
            'class': 'form-control',
            'autofocus': 'autofocus' if autofocus else '',
        }
    )


def make_role_widget(autofocus=False):
    return forms.widgets.Select(
        attrs={
            'class': 'form-control',
            'autofocus': 'autofocus' if autofocus else '',
        }
    )


def make_gender_widget(autofocus=False):
    return forms.widgets.RadioSelect(
        attrs={
            'autofocus': 'autofocus' if autofocus else '',
        }
    )


def make_relationship_type_widget(autofocus=False):
    return forms.widgets.Select(
        attrs={
            'class': 'form-control',
            'autofocus': 'autofocus' if autofocus else '',
        }
    )


def make_event_type_widget(autofocus=False):
    return forms.widgets.Select(
        attrs={
            'class': 'form-control',
            'autofocus': 'autofocus' if autofocus else '',
        }
    )


# def make_person_widget(autofocus=False):
#     return forms.widgets.TextInput(
#         attrs={
#             'type': 'text', 'class': 'text-field form-control basicAutoComplete',
#             'autocomplete': 'off', 'autofocus': 'autofocus' if autofocus else '',
#         }
#     )


def make_status_widget(autofocus=False):
    return forms.widgets.RadioSelect(
        attrs={
            'autofocus': 'autofocus' if autofocus else '',
        }
    )


def make_text_widget(autofocus=False):
    return forms.widgets.TextInput(
        attrs={
            'type': 'text', 'class': 'text-field',
            'autofocus': 'autofocus' if autofocus else '',
        }
    )


def make_description_widget(autofocus=False):
    return forms.widgets.Textarea(
        attrs={
            'rows': 10, 'cols': 50,
            'class': 'text-field',
            'autofocus': 'autofocus' if autofocus else '',
        }
    )


def make_visibility_widget(autofocus=False):
    return forms.widgets.Select(
        attrs={
            'choices': Visibility.choices,
            'autofocus': 'autofocus' if autofocus else '',
        }
    )


def make_date_widget(autofocus=False):
    return forms.widgets.DateInput(
        format='%d %b %Y', # this is necessary for rendering an existing date object in the form input text field with the desired format
        attrs={
            'type': 'text', 'class': 'date-field',
            'min': DATE_VALIDATORS[0].limit_value.isoformat(),
            'max': DATE_VALIDATORS[1].limit_value.isoformat(),
            'autofocus': 'autofocus' if autofocus else '',
        }
    )
    # return forms.widgets.SelectDateWidget(
    #     years=list(reversed(range(START_YEAR, END_YEAR+1)))
    # )


############
### Tree ###
############

def make_tree_form_class(tree):
    person_queryset = Person.objects.filter(tree=tree) if tree else Person.objects.none()
    
    class TreeForm(forms.ModelForm):
        slug = forms.SlugField(
            label=_('URL Slug'),
            max_length=100,
            required=False,
            help_text=_('URL identifier for this tree (e.g. "my-family"). Leave blank to auto-generate from the name.'),
            widget=make_text_widget(),
        )
        root_person = make_person_field(tree=tree, person_queryset=person_queryset, label=_('Root Person'), autofocus=False, required=False)
        me_person = make_person_field(tree=tree, person_queryset=person_queryset, label=_('Me'), autofocus=False, required=False)
        
        class Meta:
            model = Tree
            fields = (
                'name',
                'slug',
                'visibility',
                'root_person',
                'root_scope',
                'me_person',
                'me_generation_offset',
                'me_gender',
            )
            labels = {
                'name': _('Name'),
                'slug': _('URL Slug'),
                'visibility': _('Visibility'),
                'root_scope': _('Subtree Scope'),
                'me_generation_offset': _('Me Generation Offset'),
                'me_gender': _('Me Gender (for offset)'),
            }
            help_texts = {
                'root_scope': _('Controls which relatives around Root Person are visible to non-private viewers.'),
                'me_generation_offset': _('Optional generation count below Root Person for "relation to me" when Me is pruned.'),
            }
            widgets = {
                'name': make_text_widget(autofocus=True),
                'visibility': make_visibility_widget(),
                'root_scope': forms.Select(attrs={'class': 'form-select'}),
                'me_generation_offset': forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
                'me_gender': forms.Select(attrs={'class': 'form-select'}),
            }
    return TreeForm


class TreeDeleteForm(forms.ModelForm):
    class Meta:
        model = Tree
        fields = []
        widgets = {
        }


class TreeAccessForm(forms.Form):
    username = forms.CharField(
        label=_('Username'),
        max_length=150,
        required=True,
        widget=forms.TextInput(attrs={
            'type': 'text',
            'class': 'form-control',
            'placeholder': _('Enter username'),
            'autocomplete': 'off',
        }),
    )
    role = forms.ModelChoiceField(
        label=_('Role'),
        queryset=TreeAccessRole.objects.all(),
        empty_label=None,
        required=True,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    can_view_private = forms.BooleanField(
        label=_('Can view private / living people'),
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def __init__(self, *args, tree=None, **kwargs):
        self.tree = tree
        super().__init__(*args, **kwargs)
        self.fields['role'].queryset = TreeAccessRole.objects.order_by('sort_order')

    def clean_username(self):
        username = (self.cleaned_data.get('username') or '').strip()
        user = User.objects.filter(username__iexact=username).first()
        if not user:
            raise ValidationError(_('No user found with username "%s".') % username)
        if self.tree and user.id == self.tree.owner_id:
            raise ValidationError(_('The tree owner already has full access to this tree.'))
        self.cleaned_user = user
        return user.username


##############
### PERSON ###
##############

class PersonForm(forms.ModelForm):
    gender = make_gender_field(autofocus=True)
    
    class Meta:
        model = Person
        fields = (
            'status',
            'gender',
            'given_name',
            'family_name',
            'birth_date',
            'death_date',
        )
        labels = {
            'status': _('Status'),
            'gender': _('Gender'),
            'given_name': _('First & Middle Names'),
            'family_name': _('Family Name'),
            'birth_date': _('Birth'),
            'death_date': _('Death'),
        }
        widgets = {
            'status': make_status_widget(autofocus=True),
            'given_name': make_text_widget(),
            'family_name': make_text_widget(),
            'birth_date': make_date_widget(),
            'death_date': make_date_widget(),
        }


class PersonDeleteForm(forms.ModelForm):
    class Meta:
        model = Person
        fields = []
        widgets = {
        }


##############
### FAMILY ###
##############

def make_family_form_class(family):
    father_queryset = Person.objects.filter(tree=family.tree, gender_code='male')
    mother_queryset = Person.objects.filter(tree=family.tree, gender_code='female')
    # child_queryset = Person.objects
    
    class FamilyForm(forms.Form):
        relationship_type = make_relationship_type_field()
        alternate = make_alternate_field()
        father = make_person_field(family.tree, father_queryset, _('Father'), autofocus=True, required=False)
        mother = make_person_field(family.tree, mother_queryset, _('Mother'), required=False)
        # child = make_person_field(family.tree, child_queryset, _('Child'))
        
        # class Meta:
            # model = Family
            # fields = (
            #     # 'father',
            #     # 'mother',
            #     # 'child',
            # )
            # labels = {
            #     # 'father': _('Father'),
            #     # 'mother': _('Mother'),
            #     # 'child': _('Child'),
            # }
            # widgets = {
            #     # 'father': make_text_widget(autofocus=False),
            #     # 'mother': make_text_widget(autofocus=False),
            #     # 'child': make_text_widget(autofocus=True),
            # }
    return FamilyForm


class FamilyDeleteForm(forms.ModelForm):
    class Meta:
        model = Family
        fields = []
        widgets = {
        }


def make_family_membership_via_add_spouse_form_class(tree, spouse_gender=None, spouse_label='Spouse'):
    person_query = Q(tree=tree)
    if spouse_gender:
        person_query &= Q(gender_code__in=(spouse_gender.code, 'unknown'))
    person_queryset = Person.objects.filter(person_query)
    
    class FamilyMembershipForm(forms.ModelForm):
        person = make_person_field(tree, person_queryset, spouse_label, autofocus=True)
        
        class Meta:
            model = FamilyMembership
            fields = (
                # 'family',
                # 'role',
                # 'relationship_type',
                'person',
            )
            labels = {
                # 'family'           : _('Family'),
                # 'role'             : _('Role'),
                # 'relationship_type': _('Type'),
                'person'           : _(spouse_label),
            }
            widgets = {
                # 'family': forms.widgets.HiddenInput(),
                # 'role': forms.widgets.HiddenInput(),
                # 'relationship_type': forms.widgets.HiddenInput(),
            }
    
        def has_changed(self): # TODO?
            return True
    return FamilyMembershipForm


def get_memberships_of_spouses(parent):
    spouse_memberships = FamilyMembership.objects.select_related(
        'family',
        'role',
        'relationship_type',
        'person',
    ).annotate(
        in_same_family=Exists(
            FamilyMembership.objects.filter(
                family=OuterRef('family__pk'),
                person=parent,
                role_code__in=('father', 'mother'),
            ),
        ),
    ).filter(
        in_same_family=True,
        role_code__in=('father', 'mother'),
    ).exclude(
        person=parent,
    )
    return spouse_memberships


def make_family_membership_via_add_child_form_class(tree, parent, spouse_memberships, child_gender=None, child_label='Child'):
    order_by = [
        OB('given_name'),
        OB('family_name'),
        OB('suffix'),
    ]
    spouse_queryset = Person.objects.filter(
        pk__in=(mem.person.pk for mem in spouse_memberships)
    ).order_by(
        *order_by
    )
    spouse_label = 'Spouse' # TODO
    
    child_queryset = Person.objects.filter(
        tree=tree,
        gender=child_gender,
    ).exclude(
        id=parent.id,
    ).order_by(
        *order_by
    )
    
    class FamilyMembershipsForm(forms.Form):
        spouse = make_person_field(tree, spouse_queryset, spouse_label, autofocus=True, required=False)
        child = make_person_field(tree, child_queryset, child_label)
        def has_changed(self): # TODO?
            return True
    return FamilyMembershipsForm


#############
### Event ###
#############

class EventTypeSelectForm(forms.Form):
    event_type = make_event_type_field(autofocus=True)


class FamilyEventTypeSelectForm(forms.Form):
    event_type = make_event_type_field(autofocus=True, category=EventType.Category.FAMILY)


class _EventForm(forms.ModelForm):
    def clean(self):
        cleaned_data = super().clean()
        try:
            date_text = cleaned_data.get('date_text')
            if date_text:
                date_text = normalize_date_text(date_text)
                cleaned_data['date_text'] = date_text
                if len(date_text):
                    date = trees_parse_date(date_text)
                    assert isinstance(date, datetime.date)
                    cleaned_data['date'] = date
        except Exception as ex:
            print(ex)
            self.add_error('date_text', _('Please enter a valid date.'))
        return cleaned_data


class EventForm(_EventForm):
    # date = make_date_field(autofocus=True, required=True)
    
    class Meta:
        model = Event
        fields = (
            'date_text',
            'location',
            'description',
        )
        labels = {
            'date_text': _('Date'),
            'location': _('Location'),
            'description': _('Description'),
        }
        widgets = {
            'location': make_text_widget(autofocus=False),
            'description': make_description_widget(),
        }


def make_family_event_add_form_class(tree, spouse_memberships):
    order_by = [
        OB('given_name'),
        OB('family_name'),
        OB('suffix'),
    ]
    spouse_queryset = Person.objects.filter(
        pk__in=(mem.person.pk for mem in spouse_memberships)
    ).order_by(
        *order_by
    )
    spouse_label = 'Spouse' # TODO
    
    class FamilyEventAddForm(EventForm):
        spouse = make_person_field(tree, spouse_queryset, spouse_label, autofocus=True, required=True)
        # date = make_date_field(required=True)
    
        class Meta(EventForm.Meta):
            fields = (
                'spouse',
                'date_text',
                'location',
                'description',
            )
        
        def clean(self):
            cleaned_data = super().clean()
            spouse = cleaned_data.get('spouse')
            if spouse is not None:
                families = [mem.family for mem in spouse_memberships if mem.person == spouse]
                if families:
                    self.instance.family = families[0]
                else:
                    self.add_error('spouse', _('Select an existing Spouse.'))
            return cleaned_data
        
        def _post_clean(self):
            if 'spouse' in self.errors:
                return
            super()._post_clean()
    return FamilyEventAddForm


class EventDeleteForm(forms.ModelForm):
    class Meta:
        model = Event
        fields = []
        widgets = {}


##########################################
### Source, Citation & Transcription   ###
##########################################

class SourceForm(_EventForm):
    class Meta:
        model = Source
        fields = (
            'source_type',
            'name',
            'date_text',
            'location',
            'author',
            'repository',
            'call_number',
            'reference_url',
            'description',
            'notes',
        )
        labels = {
            'source_type': _('Source Type'),
            'name': _('Name'),
            'date_text': _('Date'),
            'location': _('Location'),
            'author': _('Author / Agency'),
            'repository': _('Repository / Archive'),
            'call_number': _('Call Number'),
            'reference_url': _('Reference URL'),
            'description': _('Description'),
            'notes': _('Notes'),
        }
        widgets = {
            'source_type': forms.widgets.Select(attrs={'class': 'form-control'}),
            'name': make_text_widget(autofocus=True),
            'date_text': make_text_widget(),
            'location': make_text_widget(),
            'author': make_text_widget(),
            'repository': make_text_widget(),
            'call_number': make_text_widget(),
            'reference_url': make_text_widget(),
            'description': make_text_widget(),
            'notes': make_description_widget(),
        }


class SourceDeleteForm(forms.ModelForm):
    class Meta:
        model = Source
        fields = []
        widgets = {}


def make_citation_form_class(tree):
    source_qs = Source.objects.filter(tree=tree).order_by(OB('name'))
    
    class CitationForm(_EventForm):
        source = forms.ModelChoiceField(
            label=_('Source'),
            queryset=source_qs,
            required=True,
            widget=forms.widgets.Select(attrs={'class': 'form-control'}),
        )
        
        class Meta:
            model = Citation
            fields = (
                'source',
                'label',
                'locator',
                'date_text',
                'reference_url',
                'notes',
                'external_key',
            )
            labels = {
                'label': _('Label'),
                'locator': _('Page / Folio / Entry Locator'),
                'date_text': _('Entry Date'),
                'reference_url': _('External Archive URL'),
                'notes': _('Notes'),
                'external_key': _('External Key (optional)'),
            }
            widgets = {
                'label': make_text_widget(autofocus=True),
                'locator': make_text_widget(),
                'date_text': make_text_widget(),
                'reference_url': make_text_widget(),
                'notes': make_description_widget(),
                'external_key': make_text_widget(),
            }
    return CitationForm


class CitationDeleteForm(forms.ModelForm):
    class Meta:
        model = Citation
        fields = []
        widgets = {}


class TranscriptionForm(forms.ModelForm):
    class Meta:
        model = Transcription
        fields = (
            'language',
            'transcription_type',
            'sort_order',
            'body_html',
        )
        labels = {
            'language': _('Language'),
            'transcription_type': _('Type'),
            'sort_order': _('Sort Order'),
            'body_html': _('Transcription HTML'),
        }
        widgets = {
            'language': forms.widgets.Select(attrs={'class': 'form-control'}),
            'transcription_type': forms.widgets.Select(attrs={'class': 'form-control'}),
            'sort_order': forms.widgets.NumberInput(attrs={'class': 'form-control'}),
            'body_html': forms.widgets.Textarea(attrs={'rows': 14, 'cols': 60, 'class': 'form-control font-monospace'}),
        }


class TranscriptionDeleteForm(forms.ModelForm):
    class Meta:
        model = Transcription
        fields = []
        widgets = {}


class CitationImageForm(forms.ModelForm):
    class Meta:
        model = CitationImage
        fields = (
            'image',
            'caption',
            'sort_order',
        )
        labels = {
            'image': _('Image File'),
            'caption': _('Caption'),
            'sort_order': _('Sort Order'),
        }
        widgets = {
            'caption': make_text_widget(),
            'sort_order': forms.widgets.NumberInput(attrs={'class': 'form-control'}),
        }


class CitationImageDeleteForm(forms.ModelForm):
    class Meta:
        model = CitationImage
        fields = []
        widgets = {}


def make_event_citation_form_class(tree, allow_citation_change=True):
    citation_qs = Citation.objects.select_related('source').filter(tree=tree).order_by(OB('source__name'), OB('label'))
    
    class EventCitationForm(forms.ModelForm):
        class Meta:
            model = EventCitation
            fields = (
                ('citation', 'evidence_type', 'confidence', 'excerpt', 'sort_order', 'notes')
                if allow_citation_change else
                ('evidence_type', 'confidence', 'excerpt', 'sort_order', 'notes')
            )
            labels = {
                'citation': _('Citation'),
                'evidence_type': _('Evidence Type'),
                'confidence': _('Confidence'),
                'excerpt': _('Excerpt'),
                'sort_order': _('Sort Order'),
                'notes': _('Notes'),
            }
            widgets = {
                'evidence_type': forms.widgets.Select(attrs={'class': 'form-control'}),
                'confidence': forms.widgets.Select(attrs={'class': 'form-control'}),
                'excerpt': forms.widgets.Textarea(attrs={'rows': 3, 'cols': 50, 'class': 'form-control'}),
                'sort_order': forms.widgets.NumberInput(attrs={'class': 'form-control'}),
                'notes': make_description_widget(),
            }
        
        if allow_citation_change:
            citation = forms.ModelChoiceField(
                label=_('Citation'),
                queryset=citation_qs,
                required=True,
                widget=forms.widgets.Select(attrs={'class': 'form-control cite-filter-select'}),
            )
    return EventCitationForm


class EventCitationDeleteForm(forms.ModelForm):
    class Meta:
        model = EventCitation
        fields = []
        widgets = {}


def make_person_citation_form_class(tree, allow_citation_change=True):
    citation_qs = Citation.objects.select_related('source').filter(tree=tree).order_by(OB('source__name'), OB('label'))
    
    class PersonCitationForm(forms.ModelForm):
        class Meta:
            model = PersonCitation
            fields = (
                ('citation', 'citation_role', 'evidence_type', 'confidence', 'page_locator', 'sort_order', 'notes')
                if allow_citation_change else
                ('citation_role', 'evidence_type', 'confidence', 'page_locator', 'sort_order', 'notes')
            )
            labels = {
                'citation': _('Citation'),
                'citation_role': _('Role in Document'),
                'evidence_type': _('Evidence Type'),
                'confidence': _('Confidence'),
                'page_locator': _('Page / Entry Locator'),
                'sort_order': _('Sort Order'),
                'notes': _('Notes'),
            }
            widgets = {
                'citation_role': forms.widgets.Select(attrs={'class': 'form-control'}),
                'evidence_type': forms.widgets.Select(attrs={'class': 'form-control'}),
                'confidence': forms.widgets.Select(attrs={'class': 'form-control'}),
                'page_locator': make_text_widget(),
                'sort_order': forms.widgets.NumberInput(attrs={'class': 'form-control'}),
                'notes': make_description_widget(),
            }
        
        if allow_citation_change:
            citation = forms.ModelChoiceField(
                label=_('Citation'),
                queryset=citation_qs,
                required=True,
                widget=forms.widgets.Select(attrs={'class': 'form-control cite-filter-select'}),
            )
    return PersonCitationForm


class PersonCitationDeleteForm(forms.ModelForm):
    class Meta:
        model = PersonCitation
        fields = []
        widgets = {}


def make_citation_link_person_form_class(tree):
    person_qs = Person.objects.filter(tree=tree)
    
    class CitationLinkPersonForm(forms.ModelForm):
        person = make_person_field(tree=tree, person_queryset=person_qs, label=_('Person'), autofocus=True, required=True)
        
        class Meta:
            model = PersonCitation
            fields = (
                'person',
                'citation_role',
                'evidence_type',
                'confidence',
                'page_locator',
                'sort_order',
                'notes',
            )
            labels = {
                'citation_role': _('Role in Document'),
                'evidence_type': _('Evidence Type'),
                'confidence': _('Confidence'),
                'page_locator': _('Page / Entry Locator'),
                'sort_order': _('Sort Order'),
                'notes': _('Notes'),
            }
            widgets = {
                'citation_role': forms.widgets.Select(attrs={'class': 'form-control'}),
                'evidence_type': forms.widgets.Select(attrs={'class': 'form-control'}),
                'confidence': forms.widgets.Select(attrs={'class': 'form-control'}),
                'page_locator': make_text_widget(),
                'sort_order': forms.widgets.NumberInput(attrs={'class': 'form-control'}),
                'notes': make_description_widget(),
            }
    return CitationLinkPersonForm


def make_citation_link_event_form_class(tree):
    event_qs = Event.objects.select_related('event_type', 'person', 'family').filter(tree=tree).order_by(OB('date'), OB('id'))
    
    class CitationLinkEventForm(forms.ModelForm):
        event = forms.ModelChoiceField(
            label=_('Event'),
            queryset=event_qs,
            required=True,
            widget=forms.widgets.Select(attrs={'class': 'form-control cite-filter-select'}),
        )
        
        class Meta:
            model = EventCitation
            fields = (
                'event',
                'evidence_type',
                'confidence',
                'excerpt',
                'sort_order',
                'notes',
            )
            labels = {
                'evidence_type': _('Evidence Type'),
                'confidence': _('Confidence'),
                'excerpt': _('Excerpt'),
                'sort_order': _('Sort Order'),
                'notes': _('Notes'),
            }
            widgets = {
                'evidence_type': forms.widgets.Select(attrs={'class': 'form-control'}),
                'confidence': forms.widgets.Select(attrs={'class': 'form-control'}),
                'excerpt': forms.widgets.Textarea(attrs={'rows': 3, 'cols': 50, 'class': 'form-control'}),
                'sort_order': forms.widgets.NumberInput(attrs={'class': 'form-control'}),
                'notes': make_description_widget(),
            }
    return CitationLinkEventForm


############
### Other ###
############

GENERATIONS_INITIAL = 4
GENERATIONS_MIN = 1
GENERATIONS_MAX_DEFAULT = 10
GENERATIONS_MAX_EXTRA = 30
GENERATIONS_MAX_INFINITY = 100

GENERATIONS_WIDGET = forms.widgets.TextInput(
    attrs={
        'type': 'number', 'class': 'generations-field th-gen-limit-select', 'autocomplete': 'off',
        'min': GENERATIONS_MIN, 'max': GENERATIONS_MAX_DEFAULT, 'step': '1',
        'data-gen-limit-select': '1',
    }
)

GENERATIONS_FIELD = forms.IntegerField(
    label=_('Generations'),
    initial=GENERATIONS_INITIAL,
    validators=[
        MinValueValidator(GENERATIONS_MIN),
        MaxValueValidator(GENERATIONS_MAX_DEFAULT),
    ],
    widget=GENERATIONS_WIDGET,
)

class GenerationLimitForm(forms.Form):
    generations = GENERATIONS_FIELD


###################################
### Showcase Site, Pages & Menu ###
###################################

class WebsiteForm(forms.ModelForm):
    class Meta:
        model = Website
        fields = (
            'title',
            'subtitle',
            'copyright',
            'contact_name',
            'contact_bio',
            'contact_email',
            'primary_tree',
            'home_page',
            'require_login',
            'default_basemap',
            'head_html',
            'status',
        )
        labels = {
            'title': _('Site Title'),
            'subtitle': _('Subtitle'),
            'copyright': _('Copyright Notice'),
            'contact_name': _('Contact Name'),
            'contact_bio': _('Contact Bio'),
            'contact_email': _('Contact Email'),
            'primary_tree': _('Primary Showcase Tree'),
            'home_page': _('Custom Home Page'),
            'require_login': _('Require login for entire site (Private Deployment Mode)'),
            'default_basemap': _('Default Map Basemap'),
            'head_html': _('Extra <head> HTML'),
            'status': _('Site Status'),
        }
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'subtitle': forms.TextInput(attrs={'class': 'form-control'}),
            'copyright': forms.TextInput(attrs={'class': 'form-control'}),
            'contact_name': forms.TextInput(attrs={'class': 'form-control'}),
            'contact_bio': forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
            'contact_email': forms.EmailInput(attrs={'class': 'form-control'}),
            'primary_tree': forms.Select(attrs={'class': 'form-select'}),
            'home_page': forms.Select(attrs={'class': 'form-select'}),
            'require_login': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'default_basemap': forms.Select(attrs={'class': 'form-select'}),
            'head_html': forms.Textarea(attrs={'rows': 4, 'class': 'form-control font-monospace'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['home_page'].queryset = Page.objects.filter(
                website=self.instance
            ).order_by('sort_order', 'title')
        self.fields['primary_tree'].queryset = Tree.objects.order_by('name')


class PageForm(forms.ModelForm):
    class Meta:
        model = Page
        fields = (
            'title',
            'short_title',
            'slug',
            'tree',
            'pub_date',
            'visibility',
            'show_in_footer',
            'show_gallery',
            'sort_order',
            'summary',
            'preview_html',
            'body_html',
            'related_people',
        )
        labels = {
            'title': _('Title'),
            'short_title': _('Short Title (for menu / footer)'),
            'slug': _('URL Slug'),
            'tree': _('Associated Tree'),
            'pub_date': _('Publication Date'),
            'visibility': _('Visibility'),
            'show_in_footer': _('Show in footer'),
            'show_gallery': _('Show attached images gallery at bottom of page'),
            'sort_order': _('Sort Order'),
            'summary': _('Summary (plain text fallback)'),
            'preview_html': _('Preview HTML (optional teaser shown on Stories index & [[page_preview:...]])'),
            'body_html': _('Page HTML (supports [[person_url:...]], [[image:...]], [[figure:...]], [[page_url:...]], [[fan]], etc.)'),
            'related_people': _('Related People'),
        }
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'short_title': forms.TextInput(attrs={'class': 'form-control'}),
            'slug': forms.TextInput(attrs={'class': 'form-control'}),
            'tree': forms.Select(attrs={'class': 'form-select'}),
            'pub_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'visibility': forms.Select(attrs={'class': 'form-select'}),
            'show_in_footer': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'show_gallery': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'sort_order': forms.NumberInput(attrs={'class': 'form-control'}),
            'summary': forms.TextInput(attrs={'class': 'form-control'}),
            'preview_html': forms.Textarea(attrs={'rows': 4, 'class': 'form-control font-monospace'}),
            'body_html': forms.Textarea(attrs={'rows': 16, 'class': 'form-control font-monospace'}),
            'related_people': forms.SelectMultiple(attrs={'class': 'form-select', 'size': 8}),
        }

    def __init__(self, *args, website=None, **kwargs):
        self.website = website
        super().__init__(*args, **kwargs)
        self.fields['tree'].queryset = Tree.objects.order_by('name')
        tree_for_people = None
        if self.instance and self.instance.tree_id:
            tree_for_people = self.instance.tree
        elif website and website.primary_tree_id:
            tree_for_people = website.primary_tree
        if tree_for_people:
            self.fields['related_people'].queryset = Person.objects.filter(
                tree=tree_for_people
            ).order_by(OB('family_name'), OB('given_name'), OB('birth_date'))
        else:
            self.fields['related_people'].queryset = Person.objects.order_by(
                OB('family_name'), OB('given_name'), OB('birth_date')
            )

    def clean_slug(self):
        slug = (self.cleaned_data.get('slug') or '').strip()
        if not slug:
            slug = slugify(self.cleaned_data.get('title') or '')
        if self.website:
            qs = Page.objects.filter(website=self.website, slug=slug)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise ValidationError(_('A page with slug "%s" already exists.') % slug)
        return slug


class PageDeleteForm(forms.ModelForm):
    class Meta:
        model = Page
        fields = []


class PageImageForm(forms.ModelForm):
    class Meta:
        model = PageImage
        fields = (
            'slug',
            'page',
            'image',
            'alt_text',
            'caption',
            'sort_order',
        )
        labels = {
            'slug': _('Image Slug (used in [[image:slug]] / [[figure:slug]])'),
            'page': _('Attach to Page (optional)'),
            'image': _('Image File'),
            'alt_text': _('Alt Text'),
            'caption': _('Caption'),
            'sort_order': _('Sort Order'),
        }
        widgets = {
            'slug': forms.TextInput(attrs={'class': 'form-control'}),
            'page': forms.Select(attrs={'class': 'form-select'}),
            'alt_text': forms.TextInput(attrs={'class': 'form-control'}),
            'caption': forms.TextInput(attrs={'class': 'form-control'}),
            'sort_order': forms.NumberInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, website=None, **kwargs):
        self.website = website
        super().__init__(*args, **kwargs)
        if website:
            self.fields['page'].queryset = Page.objects.filter(website=website).order_by('sort_order', 'title')

    def clean_slug(self):
        slug = (self.cleaned_data.get('slug') or '').strip()
        if self.website:
            qs = PageImage.objects.filter(website=self.website, slug=slug)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise ValidationError(_('An image with slug "%s" already exists.') % slug)
        return slug


class PageImageDeleteForm(forms.ModelForm):
    class Meta:
        model = PageImage
        fields = []


class MenuItemForm(forms.ModelForm):
    class Meta:
        model = MenuItem
        fields = (
            'label',
            'parent',
            'target_type',
            'page',
            'tree',
            'custom_url',
            'sort_order',
            'is_visible',
            'open_in_new_tab',
        )
        labels = {
            'label': _('Label'),
            'parent': _('Parent Dropdown (optional)'),
            'target_type': _('Target Type'),
            'page': _('Target Page'),
            'tree': _('Target Tree (defaults to Primary Tree)'),
            'custom_url': _('Custom URL'),
            'sort_order': _('Sort Order'),
            'is_visible': _('Visible'),
            'open_in_new_tab': _('Open in new tab'),
        }
        widgets = {
            'label': forms.TextInput(attrs={'class': 'form-control'}),
            'parent': forms.Select(attrs={'class': 'form-select'}),
            'target_type': forms.Select(attrs={'class': 'form-select'}),
            'page': forms.Select(attrs={'class': 'form-select'}),
            'tree': forms.Select(attrs={'class': 'form-select'}),
            'custom_url': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'https://... or /path/'}),
            'sort_order': forms.NumberInput(attrs={'class': 'form-control'}),
            'is_visible': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'open_in_new_tab': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, website=None, **kwargs):
        self.website = website
        super().__init__(*args, **kwargs)
        if website:
            parent_qs = MenuItem.objects.filter(
                website=website,
                parent__isnull=True,
                target_type=MenuItemTarget.DROPDOWN,
            ).order_by('sort_order', 'id')
            if self.instance and self.instance.pk:
                parent_qs = parent_qs.exclude(pk=self.instance.pk)
            self.fields['parent'].queryset = parent_qs
            self.fields['page'].queryset = Page.objects.filter(website=website).order_by('sort_order', 'title')
        self.fields['tree'].queryset = Tree.objects.order_by('name')


#############
### Place ###
#############

class PlaceForm(forms.ModelForm):
    class Meta:
        model = Place
        fields = (
            'name',
            'locality',
            'county',
            'region',
            'country',
            'latitude',
            'longitude',
            'precision',
            'gov_id',
            'notes',
        )
        labels = {
            'name': _('Place Name'),
            'locality': _('Locality / Village / Town'),
            'county': _('County / Kreis'),
            'region': _('Region / State / Province'),
            'country': _('Country'),
            'latitude': _('Latitude'),
            'longitude': _('Longitude'),
            'precision': _('Coordinate Precision'),
            'gov_id': _('GOV Gazetteer ID (optional)'),
            'notes': _('Research Notes'),
        }
        widgets = {
            'name': make_text_widget(autofocus=True),
            'locality': make_text_widget(),
            'county': make_text_widget(),
            'region': make_text_widget(),
            'country': make_text_widget(),
            'latitude': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.000001', 'min': '-90', 'max': '90'}),
            'longitude': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.000001', 'min': '-180', 'max': '180'}),
            'precision': forms.Select(attrs={'class': 'form-select'}),
            'gov_id': make_text_widget(),
            'notes': forms.Textarea(attrs={'rows': 4, 'cols': 50, 'class': 'text-field'}),
        }

    def clean(self):
        cleaned = super().clean()
        lat = cleaned.get('latitude')
        lng = cleaned.get('longitude')
        if (lat is None) != (lng is None):
            raise ValidationError(_('Provide both Latitude and Longitude, or leave both blank.'))
        if lat is not None and not (-90.0 <= float(lat) <= 90.0):
            self.add_error('latitude', _('Latitude must be between -90 and 90.'))
        if lng is not None and not (-180.0 <= float(lng) <= 180.0):
            self.add_error('longitude', _('Longitude must be between -180 and 180.'))
        return cleaned


    