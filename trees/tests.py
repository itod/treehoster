"""Self-contained open-source test suite for TreeHoster.

Builds a synthetic multi-generation fictional family tree inside `BaseTest.setUpTestData`
so `python manage.py test trees` passes cleanly on any fresh clone with zero personal data.
"""

import datetime
import io
import json
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.http import Http404
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import resolve, reverse

User = get_user_model()
from trees.management.commands.seed_enums import seed_domain_enums
from trees.models import (
    Citation,
    CitationImage,
    CitationRole,
    ConfidenceLevel,
    Event,
    EventCitation,
    EventType,
    EvidenceType,
    Family,
    FamilyMembership,
    Gender,
    Language,
    MenuItem,
    MenuItemTarget,
    Page,
    PageImage,
    Person,
    PersonCitation,
    Place,
    RootScope,
    Source,
    SourceType,
    Tag,
    TagGroup,
    TagMembership,
    Transcription,
    TranscriptionType,
    Tree,
    TreeAccess,
    TreeAccessRole,
    Visibility,
    Website,
)


@override_settings(REQUIRE_LOGIN=False)
class BaseTest(TestCase):
    """Base test case providing a synthetic 7-generation fictional family tree."""

    @classmethod
    def _create_person(
        cls,
        tree,
        given_name,
        family_name,
        gender_code,
        birth_year=None,
        death_year=None,
        birth_location=None,
        birth_date=None,
        visibility=Visibility.PUBLIC,
        status_code=None,
    ):
        if birth_date is None and birth_year is not None:
            birth_date = datetime.date(birth_year, 1, 1)
        death_date = datetime.date(death_year, 1, 1) if death_year is not None else None

        if status_code is None:
            if death_year is not None or (birth_year is not None and birth_year < 1900):
                status_code = 'deceased'
            else:
                status_code = 'living'

        person = Person.objects.create(
            tree=tree,
            gender_code=gender_code,
            given_name=given_name,
            family_name=family_name,
            birth_date=birth_date,
            death_date=death_date,
            status_code=status_code,
            visibility=visibility,
        )
        person.update_year_range()
        person.save(update_fields=['year_range'])

        if birth_date is not None or birth_location:
            Event.objects.create(
                tree=tree,
                person=person,
                event_type_code='birth',
                date=birth_date,
                date_text=str(birth_date.year) if birth_date else '',
                location=birth_location,
                priority=0,
            )

        if death_date is not None:
            Event.objects.create(
                tree=tree,
                person=person,
                event_type_code='death',
                date=death_date,
                date_text=str(death_date.year),
                priority=0,
            )

        # Every person starts with a leaf child membership; _create_family attaches family=...
        cls._child_memberships[person.id] = FamilyMembership.objects.create(
            family=None,
            person=person,
            role_code='child',
            relationship_type_code='biological',
        )
        return person

    @classmethod
    def _create_family(cls, tree, father=None, mother=None, children=(), marriage_date=None, marriage_location=None):
        family = Family.objects.create(tree=tree)
        if father is not None:
            FamilyMembership.objects.create(
                family=family,
                person=father,
                role_code='father',
                relationship_type_code='biological',
                priority=0,
            )
        if mother is not None:
            FamilyMembership.objects.create(
                family=family,
                person=mother,
                role_code='mother',
                relationship_type_code='biological',
                priority=0,
            )
        for child in children:
            mem = cls._child_memberships[child.id]
            mem.family = family
            mem.save(update_fields=['family'])

        if marriage_date is not None or marriage_location:
            Event.objects.create(
                tree=tree,
                family=family,
                event_type_code='marriage',
                date=marriage_date,
                date_text=marriage_date.strftime('%-d %b %Y') if marriage_date else '',
                location=marriage_location,
                priority=0,
            )
        return family

    @classmethod
    def setUpTestData(cls):
        seed_domain_enums()
        cls._child_memberships = {}

        cls.owner = User.objects.create_user(
            username='sample_owner',
            email='owner@example.com',
            password='password123',
        )
        tree = Tree.objects.create(
            owner=cls.owner,
            name='Sample Family Tree',
            visibility=Visibility.PUBLIC,
        )

        # Root & descendants
        alex = cls._create_person(tree, 'Alex', 'Miller', 'male', 1977, birth_location='Columbus, Ohio, USA')
        owen = cls._create_person(tree, 'Owen', 'Miller', 'male', 2005, birth_location='Columbus, Ohio, USA')
        leo = cls._create_person(tree, 'Leo', 'Miller', 'male', 2030, birth_location='Columbus, Ohio, USA')
        cls._create_family(tree, father=alex, children=(owen,))
        cls._create_family(tree, father=owen, children=(leo,))

        # Gen 2 (Parents of Alex) + Alex's brother Brian
        david = cls._create_person(tree, 'David', 'Miller', 'male', 1945, birth_location='Akron, Ohio, USA')
        brian = cls._create_person(tree, 'Brian', 'Miller', 'male', 1975, birth_location='Akron, Ohio, USA')
        claire = cls._create_person(tree, 'Claire', 'Weber', 'female', 1947, birth_location='Cleveland, Ohio, USA')
        cls._create_family(tree, father=david, mother=claire, children=(brian, alex))

        # Gen 3 (Grandparents) + Alex's paternal uncle Charles
        robert = cls._create_person(tree, 'Robert', 'Miller', 'male', 1912, 1988, birth_location='Akron, Ohio, USA')
        charles = cls._create_person(tree, 'Charles', 'Miller', 'male', 1940, birth_location='Akron, Ohio, USA')
        evelyn = cls._create_person(tree, 'Evelyn', 'Parker', 'female', 1914, 1995, birth_location='London, England')
        cls._create_family(tree, father=robert, mother=evelyn, children=(charles, david))

        george = cls._create_person(tree, 'George', 'Weber', 'male', 1915, 1990, birth_location='Berlin, Germany')
        selma = cls._create_person(tree, 'Selma', 'Klein', 'female', 1911, 1971, birth_location='Akron, Ohio, USA')
        cls._create_family(tree, father=george, mother=selma, children=(claire,))

        # Gen 4 (Great-grandparents) + Victor Klein (granduncle)
        karl = cls._create_person(tree, 'Karl', 'Miller', 'male', 1870, 1940, birth_location='Berlin, Germany')
        Event.objects.create(
            tree=tree,
            person=karl,
            event_type_code='baptism',
            date=datetime.date(1870, 5, 29),
            date_text='29 May 1870',
            location='Berlin, Germany',
            priority=0,
        )
        edith = cls._create_person(tree, 'Edith', 'Baker', 'female', 1872, 1948, birth_location='Kent, England')
        cls._create_family(tree, father=karl, mother=edith, children=(robert,))

        john_p = cls._create_person(tree, 'John', 'Parker', 'male', 1875, 1950, birth_location='York, England')
        sarah_f = cls._create_person(tree, 'Sarah', 'Foster', 'female', 1877, 1952, birth_location='Wales')
        cls._create_family(tree, father=john_p, mother=sarah_f, children=(evelyn,))

        arthur = cls._create_person(tree, 'Arthur', 'Weber', 'male', 1878, 1955, birth_location='Bavaria, Germany')
        martha = cls._create_person(tree, 'Martha', 'Stone', 'female', 1880, 1960, birth_location='Ohio, USA')
        cls._create_family(tree, father=arthur, mother=martha, children=(george,))

        heinrich = cls._create_person(tree, 'Heinrich', 'Klein', 'male', 1884, 1970, birth_location='Baden, Germany')
        margaret = cls._create_person(tree, 'Margaret', 'Vogel', 'female', 1883, 1973, birth_location='Bavaria, Germany')
        victor = cls._create_person(tree, 'Victor', 'Klein', 'male', 1920, 2001, birth_location='Ohio, USA')
        cls._create_family(tree, father=heinrich, mother=margaret, children=(selma, victor))

        # Gen 5 (2nd great-grandparents)
        friedrich = cls._create_person(tree, 'Friedrich', 'Miller', 'male', 1843, 1910, birth_location='Westpreußen, Deutschland')
        florentine = cls._create_person(tree, 'Florentine', 'Hartmann', 'female', 1844, 1918, birth_location='Westpreußen, Deutschland')
        bertha = cls._create_person(tree, 'Bertha', 'Miller', 'female', 1867, 1930, birth_location='Berlin, Germany')
        julius = cls._create_person(tree, 'Julius', 'Miller', 'male', 1875, 1945, birth_location='Berlin, Germany')
        cls._create_family(tree, father=friedrich, mother=florentine, children=(bertha, karl, julius))

        wilhelm = cls._create_person(tree, 'Wilhelm', 'Klein', 'male', 1857, 1952, birth_location='Alsace, France')
        salomea = cls._create_person(tree, 'Salomea', 'Braun', 'female', 1859, 1897, birth_location='Alsace, France')
        martin = cls._create_person(tree, 'Martin', 'Klein', 'male', 1890, 1965, birth_location='Alsace, France')
        cls._create_family(tree, father=wilhelm, mother=salomea, children=(heinrich, martin))

        # Gen 6 (3rd great-grandparents) + Franz Hartmann (2nd great-granduncle) + Auguste Hartmann marriage
        michael = cls._create_person(tree, 'Michael', 'Miller', 'male', 1776, 1832, birth_location='Westpreußen, Deutschland')
        helena = cls._create_person(tree, 'Helena', 'Brandt', 'female', 1785, 1845, birth_location='Westpreußen, Deutschland')
        cls._create_family(tree, father=michael, mother=helena, children=(friedrich,))
        second_wife = cls._create_person(tree, 'Maria', 'Krause', 'female', 1790, 1850, birth_location='Westpreußen, Deutschland')
        cls._create_family(
            tree,
            father=michael,
            mother=second_wife,
            marriage_date=datetime.date(1821, 6, 10),
            marriage_location='Elbing, Westpreußen, Deutschland',
        )

        carl_h = cls._create_person(tree, 'Carl', 'Hartmann', 'male', 1797, 1871, birth_location='Westpreußen, Deutschland')
        dorothea = cls._create_person(tree, 'Dorothea', 'Schulz', 'female', 1800, 1868, birth_location='Westpreußen, Deutschland')
        franz = cls._create_person(tree, 'Franz', 'Hartmann', 'male', 1835, 1900, birth_location='Westpreußen, Deutschland')
        auguste = cls._create_person(tree, 'Auguste', 'Hartmann', 'female', 1846, 1915, birth_location='Westpreußen, Deutschland')
        cls._create_family(tree, father=carl_h, mother=dorothea, children=(franz, florentine, auguste))

        ernst = cls._create_person(tree, 'Ernst', 'Becker', 'male', 1842, 1912, birth_location='Munich, Bavaria, Germany')
        cls._create_family(
            tree,
            father=ernst,
            mother=auguste,
            marriage_date=datetime.date(1868, 11, 24),
            marriage_location='Munich, Bavaria, Germany',
        )

        andreas = cls._create_person(tree, 'Andreas', 'Klein', 'male', 1817, 1901, birth_location='Alsace, France')
        karolina = cls._create_person(tree, 'Karolina', 'Richter', 'female', 1830, 1909, birth_location='Baden, Germany')
        cls._create_family(tree, father=andreas, mother=karolina, children=(wilhelm,))

        # Gen 7 (4th great-grandfather Lukas Klein -> distant cousin Otto Klein = 2nd cousin 3x removed)
        lukas = cls._create_person(tree, 'Lukas', 'Klein', 'male', 1787, 1860, birth_location='Alsace, France')
        peter = cls._create_person(tree, 'Peter', 'Klein', 'male', 1819, 1888, birth_location='Alsace, France')
        jakob = cls._create_person(tree, 'Jakob', 'Klein', 'male', 1848, 1920, birth_location='Alsace, France')
        otto = cls._create_person(tree, 'Otto', 'Klein', 'male', 1877, 1950, birth_location='Alsace, France')
        cls._create_family(tree, father=lukas, children=(andreas, peter))
        cls._create_family(tree, father=peter, children=(jakob,))
        cls._create_family(tree, father=jakob, children=(otto,))

        tree.root_person = alex
        tree.me_person = alex
        tree.save()
        tree.update_person_visibility()
        tree.update_direct_ancestors()
        cls.tree_id = tree.id

    def setUp(self):
        self.tree = Tree.objects.select_related('root_person', 'me_person').get(id=self.tree_id)

    def find_person(self, given_name, family_name, birth_year=''):
        return self.tree.find_person(given_name, family_name, birth_year)


class TreeSpanTests(BaseTest):
    def test_side_keys(self):
        father = self.find_person('David', 'Miller')
        tree_span = father.get_tree_span_to_me()

        self.assertIs(tree_span.lhs_person, tree_span.person['lhs'])
        self.assertIs(tree_span.rhs_person, tree_span.person['rhs'])
        self.assertIsNot(tree_span.lhs_person, tree_span.person['rhs'])
        self.assertIsNot(tree_span.rhs_person, tree_span.person['lhs'])

        self.assertIs(tree_span.lhs_mrca, tree_span.mrca['lhs'])
        self.assertIs(tree_span.rhs_mrca, tree_span.mrca['rhs'])
        self.assertIsNot(tree_span.lhs_mrca, tree_span.mrca['rhs'])
        self.assertIsNot(tree_span.rhs_mrca, tree_span.mrca['lhs'])

        self.assertIs(tree_span.lhs_tafel_tab, tree_span.tafel_tab['lhs'])
        self.assertIs(tree_span.rhs_tafel_tab, tree_span.tafel_tab['rhs'])
        self.assertIsNot(tree_span.lhs_tafel_tab, tree_span.tafel_tab['rhs'])
        self.assertIsNot(tree_span.rhs_tafel_tab, tree_span.tafel_tab['lhs'])

        self.assertIs(tree_span.path_from_mrca_to_lhs, tree_span.path_from_mrca_to['lhs'])
        self.assertIs(tree_span.path_from_mrca_to_rhs, tree_span.path_from_mrca_to['rhs'])
        self.assertIsNot(tree_span.path_from_mrca_to_lhs, tree_span.path_from_mrca_to['rhs'])
        self.assertIsNot(tree_span.path_from_mrca_to_rhs, tree_span.path_from_mrca_to['lhs'])

        self.assertIs(tree_span.relation_to_lhs, tree_span.relation_to['lhs'])
        self.assertIs(tree_span.relation_to_rhs, tree_span.relation_to['rhs'])
        self.assertIsNot(tree_span.relation_to_lhs, tree_span.relation_to['rhs'])
        self.assertIsNot(tree_span.relation_to_rhs, tree_span.relation_to['lhs'])

    def test_self(self):
        people = [self.tree.me_person, self.find_person('Alex', 'Miller')]
        for me in people:
            tree_span = me.get_tree_span_to_me()
            self.assertEqual(self.tree.me_person, tree_span.lhs_mrca.person)
            self.assertEqual('self', tree_span.relation_to_lhs.other)
            self.assertEqual('self', tree_span.relation_to_rhs.other)
            self.assertEqual('self', tree_span.relation_to_lhs.mrca)
            self.assertEqual('self', tree_span.relation_to_rhs.mrca)

    def test_son(self):
        son = self.find_person('Owen', 'Miller')
        tree_span = son.get_tree_span_to_me()
        self.assertEqual(self.tree.me_person, tree_span.lhs_mrca.person)
        self.assertEqual('son', tree_span.relation_to_lhs.other)
        self.assertEqual('father', tree_span.relation_to_rhs.other)
        self.assertEqual('self', tree_span.relation_to_lhs.mrca)
        self.assertEqual('father', tree_span.relation_to_rhs.mrca)

    def test_grandson(self):
        grandson = self.find_person('Leo', 'Miller')
        tree_span = grandson.get_tree_span_to_me()
        self.assertEqual(self.tree.me_person, tree_span.lhs_mrca.person)
        self.assertEqual('grandson', tree_span.relation_to_lhs.other)
        self.assertEqual('grandfather', tree_span.relation_to_rhs.other)
        self.assertEqual('self', tree_span.relation_to_lhs.mrca)
        self.assertEqual('grandfather', tree_span.relation_to_rhs.mrca)

    def test_father(self):
        father = self.find_person('David', 'Miller')
        tree_span = father.get_tree_span_to_me()
        self.assertEqual(father, tree_span.lhs_mrca.person)
        self.assertEqual('father', tree_span.relation_to_lhs.other)
        self.assertEqual('son', tree_span.relation_to_rhs.other)
        self.assertEqual('father', tree_span.relation_to_lhs.mrca)
        self.assertEqual('self', tree_span.relation_to_rhs.mrca)
        self.assertEqual('father', tree_span.lhs_mrca.side)
        self.assertEqual('none', tree_span.rhs_mrca.side)

    def test_brother(self):
        father = self.find_person('David', 'Miller')
        brother = self.find_person('Brian', 'Miller')
        tree_span = brother.get_tree_span_to_me()
        self.assertEqual(father, tree_span.lhs_mrca.person)
        self.assertEqual('brother', tree_span.relation_to_lhs.other)
        self.assertEqual('brother', tree_span.relation_to_rhs.other)
        self.assertEqual('father', tree_span.relation_to_lhs.mrca)
        self.assertEqual('father', tree_span.relation_to_rhs.mrca)
        self.assertEqual('father', tree_span.lhs_mrca.side)
        self.assertEqual('father', tree_span.rhs_mrca.side)

    def test_grandfather(self):
        grandfather = self.find_person('Robert', 'Miller')
        tree_span = grandfather.get_tree_span_to_me()
        self.assertEqual(grandfather, tree_span.lhs_mrca.person)
        self.assertEqual('grandfather', tree_span.relation_to_lhs.other)
        self.assertEqual('grandson', tree_span.relation_to_rhs.other)
        self.assertEqual('grandfather', tree_span.relation_to_lhs.mrca)
        self.assertEqual('self', tree_span.relation_to_rhs.mrca)
        self.assertEqual('father', tree_span.lhs_mrca.side)
        self.assertEqual('none', tree_span.rhs_mrca.side)

    def test_3rd_great_grandmother(self):
        grandmother = self.find_person('Karolina', 'Richter', 1830)
        tree_span = grandmother.get_tree_span_to_me()
        self.assertEqual(grandmother, tree_span.lhs_mrca.person)
        self.assertEqual('3rd great-grandmother', tree_span.relation_to_lhs.other)
        self.assertEqual('3rd great-grandson', tree_span.relation_to_rhs.other)
        self.assertEqual('3rd great-grandmother', tree_span.relation_to_lhs.mrca)
        self.assertEqual('self', tree_span.relation_to_rhs.mrca)
        self.assertEqual('mother', tree_span.lhs_mrca.side)
        self.assertEqual('none', tree_span.rhs_mrca.side)

    def test_uncle(self):
        uncle = self.find_person('Charles', 'Miller')
        grandfather = self.find_person('Robert', 'Miller')
        tree_span = uncle.get_tree_span_to_me()
        self.assertEqual(grandfather, tree_span.lhs_mrca.person)
        self.assertEqual('uncle', tree_span.relation_to_lhs.other)
        self.assertEqual('nephew', tree_span.relation_to_rhs.other)
        self.assertEqual('grandfather', tree_span.relation_to_lhs.mrca)
        self.assertEqual('father', tree_span.relation_to_rhs.mrca)
        self.assertEqual('father', tree_span.lhs_mrca.side)
        self.assertEqual('father', tree_span.rhs_mrca.side)

    def test_granduncle(self):
        uncle = self.find_person('Victor', 'Klein', 1920)
        grandfather = self.find_person('Heinrich', 'Klein', 1884)
        tree_span = uncle.get_tree_span_to_me()
        self.assertEqual(grandfather, tree_span.lhs_mrca.person)
        self.assertEqual('granduncle', tree_span.relation_to_lhs.other)
        self.assertEqual('grandnephew', tree_span.relation_to_rhs.other)
        self.assertEqual('great-grandfather', tree_span.relation_to_lhs.mrca)
        self.assertEqual('father', tree_span.relation_to_rhs.mrca)
        self.assertEqual('mother', tree_span.lhs_mrca.side)
        self.assertEqual('father', tree_span.rhs_mrca.side)

    def test_great_granduncle(self):
        uncle = self.find_person('Martin', 'Klein', 1890)
        grandfather = self.find_person('Wilhelm', 'Klein', 1857)
        tree_span = uncle.get_tree_span_to_me()
        self.assertEqual(grandfather, tree_span.lhs_mrca.person)
        self.assertEqual('great-granduncle', tree_span.relation_to_lhs.other)
        self.assertEqual('great-grandnephew', tree_span.relation_to_rhs.other)
        self.assertEqual('2nd great-grandfather', tree_span.relation_to_lhs.mrca)
        self.assertEqual('father', tree_span.relation_to_rhs.mrca)
        self.assertEqual('mother', tree_span.lhs_mrca.side)
        self.assertEqual('father', tree_span.rhs_mrca.side)

    def test_2nd_great_granduncle(self):
        uncle = self.find_person('Franz', 'Hartmann', 1835)
        grandfather = self.find_person('Carl', 'Hartmann', 1797)
        tree_span = uncle.get_tree_span_to_me()
        self.assertEqual(grandfather, tree_span.lhs_mrca.person)
        self.assertEqual('2nd great-granduncle', tree_span.relation_to_lhs.other)
        self.assertEqual('2nd great-grandnephew', tree_span.relation_to_rhs.other)
        self.assertEqual('3rd great-grandfather', tree_span.relation_to_lhs.mrca)
        self.assertEqual('father', tree_span.relation_to_rhs.mrca)
        self.assertEqual('father', tree_span.lhs_mrca.side)
        self.assertEqual('father', tree_span.rhs_mrca.side)

    def test_3rd_great_grandfather(self):
        grandfather = self.find_person('Andreas', 'Klein', 1817)
        tree_span = grandfather.get_tree_span_to_me()
        self.assertEqual(grandfather, tree_span.lhs_mrca.person)
        self.assertEqual('3rd great-grandfather', tree_span.relation_to_lhs.other)
        self.assertEqual('3rd great-grandson', tree_span.relation_to_rhs.other)
        self.assertEqual('3rd great-grandfather', tree_span.relation_to_lhs.mrca)
        self.assertEqual('self', tree_span.relation_to_rhs.mrca)
        self.assertEqual('mother', tree_span.lhs_mrca.side)
        self.assertEqual('none', tree_span.rhs_mrca.side)

    def test_distant_cousin(self):
        me = self.tree.me_person
        cousin = self.find_person('Otto', 'Klein', 1877)
        grandfather = self.find_person('Lukas', 'Klein', 1787)
        tree_span = cousin.get_tree_span_to_me()
        self.assertEqual(grandfather, tree_span.lhs_mrca.person)
        self.assertEqual('2nd cousin 3x removed', tree_span.relation_to_lhs.other)
        self.assertEqual('2nd cousin 3x removed', tree_span.relation_to_rhs.other)
        self.assertEqual('4th great-grandfather', tree_span.relation_to_lhs.mrca)
        self.assertEqual('great-grandfather', tree_span.relation_to_rhs.mrca)
        self.assertEqual('mother', tree_span.lhs_mrca.side)
        self.assertEqual('father', tree_span.rhs_mrca.side)

        self.assertEqual(7, len(tree_span.path_from_mrca_to_lhs))
        self.assertEqual(grandfather, tree_span.path_from_mrca_to_lhs[0].person)
        self.assertEqual(me, tree_span.path_from_mrca_to_lhs[-1].person)

        self.assertEqual(4, len(tree_span.path_from_mrca_to_rhs))
        self.assertEqual(grandfather, tree_span.path_from_mrca_to_rhs[0].person)
        self.assertEqual(cousin, tree_span.path_from_mrca_to_rhs[-1].person)

    def test_cousin_once_removed(self):
        span = self.tree.me_person.get_tree_span_to_me()
        mrca = SimpleNamespace(level=2)
        self.assertEqual('1st cousin', span.get_cousin_description(self.tree.me_person, mrca, 0))
        self.assertEqual('1st cousin 1x removed', span.get_cousin_description(self.tree.me_person, mrca, 1))
        self.assertEqual('1st cousin 2x removed', span.get_cousin_description(self.tree.me_person, mrca, 2))

    def test_unrelated_people_safe_defaults(self):
        stranger = Person.objects.create(
            tree=self.tree,
            gender_code='male',
            given_name='Unrelated',
            family_name='Person',
            year_range='?-?',
        )
        FamilyMembership.objects.create(
            family=None,
            person=stranger,
            role_code='child',
            relationship_type_code='biological',
        )
        span = stranger.get_tree_span_to_me()
        self.assertIsNone(span.mrca_person)
        self.assertEqual([], span.path_from_mrca_to_lhs)
        self.assertEqual([], span.path_from_mrca_to_rhs)
        self.assertIsNone(span.relation_to_lhs)
        self.assertIsNone(span.relation_to_rhs)


class TafelTests(BaseTest):
    def test_ancestors(self):
        root = self.find_person('Alex', 'Miller')
        include_root = True
        ancestors = list(root.get_ancestor_memberships(include_root))
        tafel_list = list(root.ahnentafel_list(include_root))

        people = (
            ('Alex', 'Miller'),
            ('David', 'Miller'),
            ('Claire', 'Weber'),
            ('Robert', 'Miller'),
            ('Evelyn', 'Parker'),
            ('George', 'Weber'),
            ('Selma', 'Klein'),
            ('Karl', 'Miller'),
            ('Edith', 'Baker'),
            ('John', 'Parker'),
            ('Sarah', 'Foster'),
            ('Arthur', 'Weber'),
            ('Martha', 'Stone'),
            ('Heinrich', 'Klein'),
            ('Margaret', 'Vogel'),
            ('Friedrich', 'Miller', 1843),
            ('Florentine', 'Hartmann'),
        )

        for i, pair in enumerate(people):
            self.assertEqual(self.find_person(*pair), tafel_list[i].person)
            self.assertEqual(self.find_person(*pair), ancestors[i].person)

    def test_descendants(self):
        root = self.find_person('Friedrich', 'Miller', 1843)
        descendants = list(root.get_descendants(include_root=False))

        people = (
            ('Bertha', 'Miller', 1867),
            ('Karl', 'Miller', 1870),
            ('Julius', 'Miller', 1875),
            ('Robert', 'Miller', 1912),
            ('Charles', 'Miller', 1940),
            ('David', 'Miller', 1945),
            ('Brian', 'Miller', 1975),
            ('Alex', 'Miller', 1977),
            ('Owen', 'Miller', 2005),
            ('Leo', 'Miller', 2030),
        )

        self.assertEqual(len(descendants), len(people))
        for i, pair in enumerate(people):
            self.assertEqual(self.find_person(*pair), descendants[i])


class EventTests(BaseTest):
    def test_person_event_properties_and_urls(self):
        person = self.tree.me_person
        event = Event.objects.create(
            tree=self.tree,
            person=person,
            event_type=EventType.cached('residence'),
            date_text='1990',
            location='Test City',
        )
        self.assertTrue(event.is_person_event)
        self.assertFalse(event.is_family_event)
        self.assertEqual(event.subject_url, person.get_absolute_url())
        self.assertEqual(event.get_absolute_url(), reverse('trees:event.detail', args=[self.tree.slug, event.id]))
        self.assertEqual(event.get_change_url(), reverse('trees:event.change', args=[self.tree.slug, event.id]))
        self.assertEqual(event.get_delete_url(), reverse('trees:event.delete', args=[self.tree.slug, event.id]))
        event.full_clean()

    def test_family_event_properties_and_urls(self):
        family = Family.objects.filter(tree=self.tree).first()
        self.assertIsNotNone(family)
        event = Event.objects.create(
            tree=self.tree,
            family=family,
            event_type=EventType.cached('marriage'),
            date_text='1995',
            location='Test City',
        )
        self.assertTrue(event.is_family_event)
        self.assertFalse(event.is_person_event)
        self.assertEqual(event.subject_url, family.get_absolute_url())
        self.assertEqual(event.get_absolute_url(), reverse('trees:event.detail', args=[self.tree.slug, event.id]))
        self.assertEqual(
            reverse('trees:event.add_select_for_family', args=[self.tree.slug, family.id]),
            f'/tree/{self.tree.slug}/family/{family.id}/event/add/',
        )
        self.assertEqual(
            reverse('trees:event.add_for_family', args=[self.tree.slug, family.id, 'marriage']),
            f'/tree/{self.tree.slug}/family/{family.id}/event/add/marriage/',
        )
        event.full_clean()

    def test_exclusive_arc_constraint_rejects_neither_and_both(self):
        person = self.tree.me_person
        family = Family.objects.filter(tree=self.tree).first()
        self.assertIsNotNone(family)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Event.objects.create(
                    tree=self.tree,
                    event_type=EventType.cached('residence'),
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Event.objects.create(
                    tree=self.tree,
                    person=person,
                    family=family,
                    event_type=EventType.cached('marriage'),
                )

    def test_clean_enforces_event_type_category(self):
        person = self.tree.me_person
        family = Family.objects.filter(tree=self.tree).first()
        self.assertIsNotNone(family)

        bad_person_event = Event(
            tree=self.tree,
            person=person,
            event_type=EventType.cached('marriage'),
        )
        with self.assertRaises(ValidationError):
            bad_person_event.clean()

        bad_family_event = Event(
            tree=self.tree,
            family=family,
            event_type=EventType.cached('birth'),
        )
        with self.assertRaises(ValidationError):
            bad_family_event.clean()


class OwnershipTests(BaseTest):
    def test_owner_only_blocks_non_owner_on_public_tree(self):
        from .views import get_event, get_family, get_person, get_tree

        other_user = User.objects.create_user(
            username='other_tester',
            email='other_tester@example.com',
            password='password123',
        )
        req = RequestFactory().get('/')
        req.user = other_user
        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()

        self.assertEqual(get_tree(req, self.tree.slug), self.tree)

        with self.assertRaises(Http404):
            get_tree(req, self.tree.slug, owner_only=True)
        with self.assertRaises(Http404):
            get_person(req, self.tree.me_person.id, owner_only=True)

        family = Family.objects.filter(tree=self.tree).first()
        if family:
            with self.assertRaises(Http404):
                get_family(req, family.id, owner_only=True)

        event = Event.objects.filter(tree=self.tree).first()
        if event:
            with self.assertRaises(Http404):
                get_event(req, event.id, owner_only=True)


class SourceCitationTests(BaseTest):
    def test_domain_enums_seeded_and_admin_url(self):
        self.assertEqual(SourceType.cached('church_register').name, 'Church Register')
        self.assertEqual(CitationRole.cached('godparent').code, 'godparent')
        self.assertEqual(EvidenceType.cached('primary').code, 'primary')
        self.assertEqual(ConfidenceLevel.cached('high').code, 'high')
        self.assertEqual(Language.cached('de').short_name, 'DE')
        self.assertEqual(Language.cached('en').short_name, 'EN')
        self.assertEqual(TranscriptionType.cached('original').code, 'original')
        self.assertIn('church_register', SourceType.cached('church_register').get_admin_url())

    def test_html_sanitizer_preserves_tables_and_strips_scripts(self):
        from .sanitizer import sanitize_transcription_html

        raw = (
            '<table><thead><tr><th colspan="2" onclick="alert(1)">Männlich.</th></tr></thead>'
            '<tbody><tr><td><i>94</i></td><td><a href="javascript:alert(1)">bad</a>'
            '<a href="https://example.com">ok</a><script>evil()</script></td></tr></tbody></table>'
        )
        cleaned = sanitize_transcription_html(raw)
        self.assertIn('<table', cleaned)
        self.assertIn('colspan="2"', cleaned)
        self.assertIn('<i>94</i>', cleaned)
        self.assertIn('href="https://example.com"', cleaned)
        self.assertNotIn('<script', cleaned)
        self.assertNotIn('onclick', cleaned)
        self.assertNotIn('javascript:', cleaned)

    def test_source_citation_transcription_links_and_constraints(self):
        source = Source.objects.create(
            tree=self.tree,
            source_type=SourceType.cached('church_register'),
            name='Berlin, Taufen 1856-1885',
        )
        citation = Citation.objects.create(
            tree=self.tree,
            source=source,
            label='Berlin, Taufen 1856-1885',
            locator='p. 202, #94',
            external_key='berlin-1870-94',
        )
        self.assertEqual(source.get_absolute_url(), reverse('trees:source.detail', args=[self.tree.slug, source.id]))
        self.assertEqual(citation.get_absolute_url(), reverse('trees:citation.detail', args=[self.tree.slug, citation.id]))
        self.assertEqual(resolve(source.get_absolute_url()).url_name, 'source.detail')
        self.assertEqual(resolve(citation.get_absolute_url()).url_name, 'citation.detail')
        self.assertEqual(resolve(reverse('trees:source.index', args=[self.tree.slug])).url_name, 'source.index')
        self.assertEqual(resolve(reverse('trees:citation.index', args=[self.tree.slug])).url_name, 'citation.index')

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Citation.objects.create(
                    tree=self.tree,
                    source=source,
                    external_key='berlin-1870-94',
                )

        t_de = Transcription.objects.create(
            citation=citation,
            language=Language.cached('de'),
            transcription_type=TranscriptionType.cached('original'),
            body_html='<table><tr><td>94</td></tr></table><script>x()</script>',
        )
        self.assertNotIn('<script', t_de.body_html)
        self.assertIn('<table>', t_de.body_html)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Transcription.objects.create(
                    citation=citation,
                    language=Language.cached('de'),
                    transcription_type=TranscriptionType.cached('original'),
                    body_html='<p>dupe</p>',
                )

        event = Event.objects.filter(tree=self.tree).first()
        self.assertIsNotNone(event)
        evt_link = EventCitation.objects.create(event=event, citation=citation)
        per_link = PersonCitation.objects.create(
            person=self.tree.me_person,
            citation=citation,
            citation_role=CitationRole.cached('subject'),
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                EventCitation.objects.create(event=event, citation=citation)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PersonCitation.objects.create(
                    person=self.tree.me_person,
                    citation=citation,
                    citation_role=CitationRole.cached('subject'),
                )

        evt_link.delete()
        per_link.delete()
        self.assertTrue(Citation.objects.filter(id=citation.id).exists())
        self.assertTrue(Source.objects.filter(id=source.id).exists())
        self.assertTrue(Transcription.objects.filter(id=t_de.id).exists())


class CitationImporterTests(BaseTest):
    TINY_PNG = (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
        b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00'
        b'\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82'
    )

    BAPTISM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<citation>
    <source>
        <title>Berlin, Taufen 1856-1885</title>
        <page>202</page>
        <archion-bild></archion-bild>
    </source>
    <bodies>
        <body lang="de">
            <div lang="de">
                <table>
                    <tr><th rowspan="2" colspan="1">Summa</th><td><i>94</i><script>bad()</script></td></tr>
                </table>
            </div>
        </body>
        <body lang="en">
            <div lang="en">
                <table>
                    <tr><th rowspan="2" colspan="1">Number</th><td><i>94</i></td></tr>
                </table>
            </div>
        </body>
    </bodies>
</citation>
"""

    MARRIAGE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<citation>
    <source>
        <title>Munich, Trauungen 1855-1880</title>
        <page>115</page>
        <archion-bild>12</archion-bild>
    </source>
    <bodies>
        <body lang="de">
            <div lang="de">
                <table>
                    <tr><th><i>Wohnort des <strike>Bräutigams</strike></i></th><td><i>Munich</i></td></tr>
                </table>
            </div>
        </body>
    </bodies>
</citation>
"""

    def test_parse_citation_filename(self):
        from treehoster.utils import normalize_date_text, trees_format_date
        from trees.importers import parse_citation_filename
        from trees.importers.citation_archive import match_event

        self.assertEqual(normalize_date_text('05 Apr 1870'), '5 Apr 1870')
        self.assertEqual(normalize_date_text('Abt. 06 Oct 1776'), 'Abt. 6 Oct 1776')
        self.assertEqual(normalize_date_text('10 Apr 1870'), '10 Apr 1870')
        self.assertEqual(normalize_date_text('1870-05-02'), '1870-05-02')
        self.assertEqual(trees_format_date(datetime.date(1870, 4, 5)), '5 Apr 1870')

        bap = parse_citation_filename('1870_Miller_Karl_Baptism_Berlin')
        self.assertEqual(bap.year, 1870)
        self.assertEqual(bap.surname, 'Miller')
        self.assertEqual(bap.given_name, 'Karl')
        self.assertEqual(bap.relationship_prefix, '')
        self.assertEqual(bap.event_type_code, 'baptism')
        self.assertEqual(bap.location, 'Berlin')

        marr = parse_citation_filename('1868_Hartmann_AuntAuguste_Marriage_Munich')
        self.assertEqual(marr.year, 1868)
        self.assertEqual(marr.surname, 'Hartmann')
        self.assertEqual(marr.given_name, 'Auguste')
        self.assertEqual(marr.relationship_prefix, 'Aunt')
        self.assertEqual(marr.event_type_code, 'marriage')
        self.assertEqual(marr.location, 'Munich')

        marr2 = parse_citation_filename('1821_Miller_MichaelSr_2ndMarriage_Elbing')
        self.assertEqual(marr2.year, 1821)
        self.assertEqual(marr2.surname, 'Miller')
        self.assertEqual(marr2.given_name, 'Michael')
        self.assertEqual(marr2.event_type_code, 'marriage')
        self.assertEqual(marr2.location, 'Elbing')

        evt, people, status = match_event(self.tree, marr2)
        self.assertEqual(status, 'matched')
        self.assertEqual(evt.event_type_code, 'marriage')
        self.assertEqual(evt.date.year, 1821)
        self.assertIn(self.find_person('Michael', 'Miller', 1776), people)

    def test_gedcom_arrival_and_departure_extraction(self):
        from trees.gedcom import Parser
        from trees.importers.gedcom import TreeBuilder

        ged = (
            "0 @I1@ INDI\n"
            "1 NAME Friedrich /Miller/\n"
            "1 EVEN\n"
            "2 TYPE Departure\n"
            "2 DATE 01 Aug 1871\n"
            "2 PLAC Hamburg, Deutschland\n"
            "1 EVEN\n"
            "2 TYPE Arrival\n"
            "2 DATE 14 Aug 1871\n"
            "2 PLAC New York, New York, USA\n"
            "1 IMMI\n"
            "2 DATE 1872\n"
            "2 PLAC Baltimore, Maryland, USA\n"
        )
        root = Parser().parse(ged)
        indi = root.find('.//INDI')
        builder = TreeBuilder()
        builder.events = []
        person = self.find_person('Friedrich', 'Miller', 1843)
        typed_evts = builder.make_typed_person_events(person, indi, './EVEN')
        immi_evts = builder.make_person_events(person, EventType.cached('arrival'), indi, './IMMI')
        self.assertEqual([e.event_type_code for e in typed_evts], ['departure', 'arrival'])
        self.assertEqual(typed_evts[0].location, 'Hamburg, Deutschland')
        self.assertEqual(typed_evts[1].location, 'New York, New York, USA')
        self.assertEqual([e.event_type_code for e in immi_evts], ['arrival'])

    def test_import_dry_run_idempotency_and_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp_dir, tempfile.TemporaryDirectory() as media_dir:
            tmp_path = Path(tmp_dir)
            bap_stem = '1870_Miller_Karl_Baptism_Berlin'
            marr_stem = '1868_Hartmann_AuntAuguste_Marriage_Munich'
            unmatched_stem = '1999_Nobody_MissingPerson_Birth_Nowhere'

            (tmp_path / f'{bap_stem}.xml').write_text(self.BAPTISM_XML, encoding='utf-8')
            (tmp_path / f'{bap_stem}.png').write_bytes(self.TINY_PNG)
            (tmp_path / f'{marr_stem}.xml').write_text(self.MARRIAGE_XML, encoding='utf-8')
            (tmp_path / f'{unmatched_stem}.xml').write_text(self.BAPTISM_XML, encoding='utf-8')
            malformed_path = tmp_path / '1870_Broken_Malformed_Baptism_Nowhere.xml'
            malformed_path.write_text('<citation><unclosed>', encoding='utf-8')

            with override_settings(MEDIA_ROOT=media_dir):
                # 1. Dry run: rolls back DB writes and copies zero images
                out = io.StringIO()
                with self.assertLogs('trees.importers.citation_archive', level='WARNING') as dry_logs:
                    call_command('import_citations', xml_dir=str(tmp_path), tree=self.tree.name, dry_run=True, stdout=out)
                self.assertTrue(any(str(malformed_path) in line for line in dry_logs.output))
                self.assertEqual(Citation.objects.filter(tree=self.tree, external_key=bap_stem).count(), 0)
                self.assertEqual(list(Path(media_dir).rglob('*')), [])

                # 2. Real import
                out = io.StringIO()
                with self.assertLogs('trees.importers.citation_archive', level='WARNING') as run_logs:
                    call_command('import_citations', xml_dir=str(tmp_path), tree=self.tree.name, stdout=out)
                self.assertTrue(any(str(malformed_path) in line for line in run_logs.output))

                bap_cite = Citation.objects.get(tree=self.tree, external_key=bap_stem)
                self.assertEqual(bap_cite.locator, 'p. 202')
                self.assertEqual(bap_cite.date, datetime.date(1870, 5, 29))
                self.assertEqual(bap_cite.date_text, '29 May 1870')
                self.assertEqual(bap_cite.transcription_set.count(), 2)
                t_de = bap_cite.transcription_set.get(language_code='de')
                self.assertEqual(t_de.transcription_type_code, 'original')
                self.assertIn('<table>', t_de.body_html)
                self.assertNotIn('<script', t_de.body_html)
                self.assertEqual(bap_cite.transcription_set.get(language_code='en').transcription_type_code, 'translation')
                self.assertEqual(bap_cite.image_set.count(), 1)
                self.assertEqual(bap_cite.image_set.first().original_filename, f'{bap_stem}.png')
                self.assertEqual(bap_cite.image_set.first().image.name, f'citations/{bap_stem}.png')
                self.assertEqual(bap_cite.event_citation_set.count(), 1)
                self.assertEqual(bap_cite.event_citation_set.first().event.event_type_code, 'baptism')
                self.assertEqual(bap_cite.person_citation_set.count(), 1)
                self.assertEqual(bap_cite.person_citation_set.first().person, self.find_person('Karl', 'Miller'))

                marr_cite = Citation.objects.get(tree=self.tree, external_key=marr_stem)
                self.assertEqual(marr_cite.locator, 'p. 115, Bild 12')
                self.assertEqual(marr_cite.date, datetime.date(1868, 11, 24))
                self.assertEqual(marr_cite.date_text, '24 Nov 1868')
                self.assertEqual(marr_cite.source.repository, 'Archion')
                self.assertIn('<strike>Bräutigams</strike>', marr_cite.transcription_set.first().body_html)
                self.assertEqual(marr_cite.event_citation_set.count(), 1)
                marr_evt = marr_cite.event_citation_set.first().event
                self.assertEqual(marr_evt.event_type_code, 'marriage')
                self.assertTrue(marr_evt.is_family_event)
                self.assertEqual(marr_evt.date.year, 1868)
                self.assertGreaterEqual(marr_cite.person_citation_set.count(), 1)

                unmatched_cite = Citation.objects.get(tree=self.tree, external_key=unmatched_stem)
                self.assertEqual(unmatched_cite.date, datetime.date(1999, 1, 1))
                self.assertEqual(unmatched_cite.date_text, '1999')

                # Manual date edit is preserved on idempotent re-run
                bap_cite.date = datetime.date(1870, 5, 30)
                bap_cite.date_text = '30 May 1870'
                bap_cite.save(update_fields=['date', 'date_text'])

                # 3. Idempotency: second run creates zero duplicates
                cite_count = Citation.objects.filter(tree=self.tree).count()
                trans_count = Transcription.objects.filter(citation__tree=self.tree).count()
                img_count = CitationImage.objects.filter(citation__tree=self.tree).count()
                ec_count = EventCitation.objects.filter(citation__tree=self.tree).count()
                pc_count = PersonCitation.objects.filter(citation__tree=self.tree).count()

                out2 = io.StringIO()
                with self.assertLogs('trees.importers.citation_archive', level='WARNING'):
                    call_command('import_citations', xml_dir=str(tmp_path), tree=self.tree.name, stdout=out2)
                self.assertEqual(Citation.objects.filter(tree=self.tree).count(), cite_count)
                self.assertEqual(Transcription.objects.filter(citation__tree=self.tree).count(), trans_count)
                self.assertEqual(CitationImage.objects.filter(citation__tree=self.tree).count(), img_count)
                self.assertEqual(EventCitation.objects.filter(citation__tree=self.tree).count(), ec_count)
                self.assertEqual(PersonCitation.objects.filter(citation__tree=self.tree).count(), pc_count)
                bap_cite.refresh_from_db()
                self.assertEqual(bap_cite.date, datetime.date(1870, 5, 30))
                self.assertEqual(bap_cite.date_text, '30 May 1870')

                # 4. Simulated DB rebuild with existing media files on disk: reuses exact filename with zero suffixes
                bap_cite.delete()
                out3 = io.StringIO()
                with self.assertLogs('trees.importers.citation_archive', level='WARNING'):
                    call_command('import_citations', xml_dir=str(tmp_path), tree=self.tree.name, stdout=out3)
                rebuilt_cite = Citation.objects.get(tree=self.tree, external_key=bap_stem)
                self.assertEqual(rebuilt_cite.image_set.first().image.name, f'citations/{bap_stem}.png')
                stored_files = [p.name for p in Path(media_dir).rglob('*.png')]
                self.assertEqual(stored_files, [f'{bap_stem}.png'])

    def test_empty_shells_slide_note_urls_umlauts_bann_and_date_tiebreak(self):
        from trees.models import Status
        from trees.importers.citation_archive import (
            build_locator,
            infer_source_type_code,
            match_event,
            parse_citation_filename,
            parse_citation_xml,
        )

        # 1. Bann / Aufgebot event alias
        bann = parse_citation_filename('1868_Hartmann_Auguste_Bann_Munich')
        self.assertEqual(bann.event_type_code, 'marriage')

        # 2. Umlaut digraph matching (Suess -> Süß) + explicit_date tie-breaking
        suss = Person.objects.create(
            tree=self.tree,
            given_name='Maria Magdalena',
            family_name='Süß',
            gender=Gender.cached('female'),
            status=Status.cached('deceased'),
        )
        suss_burial = Event.objects.create(
            tree=self.tree,
            person=suss,
            event_type=EventType.cached('burial'),
            date=datetime.date(1773, 11, 8),
            date_text='8 Nov 1773',
            location='Steinseltz',
        )
        evt, people, status = match_event(
            self.tree,
            parse_citation_filename('1773_Suess_MariaMagdalena_Burial_Steinseltz'),
        )
        self.assertEqual(status, 'matched')
        self.assertEqual(evt.id, suss_burial.id)
        self.assertEqual([p.id for p in people], [suss.id])

        # Two same-name people born in the same year & town disambiguated by explicit XML <date>
        p1 = Person.objects.create(
            tree=self.tree, given_name='Michael', family_name='Vogel',
            gender=Gender.cached('male'), status=Status.cached('deceased'),
        )
        p2 = Person.objects.create(
            tree=self.tree, given_name='Michael', family_name='Vogel',
            gender=Gender.cached('male'), status=Status.cached('deceased'),
        )
        e1 = Event.objects.create(
            tree=self.tree, person=p1, event_type=EventType.cached('birth'),
            date=datetime.date(1846, 9, 30), date_text='30 Sep 1846', location='Hunspach',
        )
        Event.objects.create(
            tree=self.tree, person=p2, event_type=EventType.cached('birth'),
            date=datetime.date(1846, 5, 21), date_text='21 May 1846', location='Hunspach',
        )
        parsed_vogel = parse_citation_filename('1846_Vogel_Michael_Birth_Hunspach')
        _, _, ambig_status = match_event(self.tree, parsed_vogel)
        self.assertEqual(ambig_status, 'ambiguous')
        matched_e, _, resolved_status = match_event(
            self.tree, parsed_vogel, explicit_date=datetime.date(1846, 9, 30)
        )
        self.assertEqual(resolved_status, 'matched')
        self.assertEqual(matched_e.id, e1.id)

        # 3. Empty HTML table shells skipped, <slide> in locator, <note> URL promoted, German/French source types
        xml_sample = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<citation>\n'
            '  <source>\n'
            '    <title>Hunspach - Registres Paroissiaux - Registre de baptêmes 1729-1784</title>\n'
            '    <page>12</page>\n'
            '    <slide>87</slide>\n'
            '  </source>\n'
            '  <bodies>\n'
            '    <body lang="en"><div lang="en"><table><tr><td>   </td></tr></table></div></body>\n'
            '    <body lang="fr"><div lang="fr"><table><tr><td></td></tr></table></div></body>\n'
            '    <body lang="de"><div lang="de"><table><tr><td>Getauft 1750</td></tr></table></div></body>\n'
            '  </bodies>\n'
            '  <note><p><a href="https://archives.example.org/record/123">Archive Link</a></p></note>\n'
            '</citation>\n'
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            xp = Path(tmp_dir) / 'sample.xml'
            xp.write_text(xml_sample, encoding='utf-8')
            parsed_xml = parse_citation_xml(xp)
            self.assertEqual(build_locator(parsed_xml), 'p. 12, Slide 87')
            self.assertEqual(parsed_xml.reference_url, 'https://archives.example.org/record/123')
            self.assertEqual(parsed_xml.notes, '')
            self.assertEqual(len(parsed_xml.transcriptions), 1)
            self.assertEqual(parsed_xml.transcriptions[0].language_code, 'de')
            self.assertEqual(infer_source_type_code(parsed_xml), 'church_register')

            xp2 = Path(tmp_dir) / 'vital.xml'
            xp2.write_text(
                '<citation><source><title>Steinseltz - Geburtsregister – 1846</title></source>'
                '<bodies/><note><p>August is implied by surrounding entries.</p></note></citation>',
                encoding='utf-8',
            )
            parsed_xml2 = parse_citation_xml(xp2)
            self.assertEqual(infer_source_type_code(parsed_xml2), 'vital_record')
            self.assertEqual(parsed_xml2.notes, 'August is implied by surrounding entries.')
            self.assertEqual(parsed_xml2.reference_url, '')


class FanViewTests(BaseTest):
    def _extract_fan_json(self, response):
        html = response.content.decode('utf-8')
        match = re.search(
            r'<script id="fan-chart-data" type="application/json">(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(match, 'fan-chart-data JSON script not found in response')
        return json.loads(match.group(1))

    def test_format_fan_years(self):
        from .views import _format_fan_years

        self.assertEqual(_format_fan_years('1763-1829'), '1763–1829')
        self.assertEqual(_format_fan_years('1797-?'), 'b. 1797')
        self.assertEqual(_format_fan_years('?-1850'), 'd. 1850')
        self.assertEqual(_format_fan_years('?-?'), '')
        self.assertEqual(_format_fan_years(''), '')

    def test_normalize_birth_country_and_extra_rules(self):
        from .geo import normalize_birth_country

        # Built-in broad historical regions -> Germany
        self.assertEqual(normalize_birth_country('Strasbourg, Bas-Rhin, France'), 'Germany')
        self.assertEqual(normalize_birth_country('Colmar, Alsace, France'), 'Germany')
        self.assertEqual(normalize_birth_country('Danzig, Westpreußen, Deutschland'), 'Germany')
        self.assertEqual(normalize_birth_country('Ostpreußen, Deutschland'), 'Germany')
        self.assertEqual(normalize_birth_country('Danzig- Westpr, Poland'), 'Germany')
        self.assertEqual(normalize_birth_country('Baden'), 'Germany')
        self.assertEqual(normalize_birth_country('Königsberg?'), 'Germany')
        # England & Wales -> England (Scotland & Ireland stay distinct)
        self.assertEqual(normalize_birth_country('Wrotham, Kent, England'), 'England')
        self.assertEqual(normalize_birth_country('Cardiff, Glamorganshire, Wales'), 'England')
        self.assertEqual(normalize_birth_country('Scotland'), 'Scotland')
        self.assertEqual(normalize_birth_country('Ir'), 'Ireland')
        # US states & historical forms -> United States
        self.assertEqual(normalize_birth_country('Columbus, Ohio, USA'), 'United States')
        self.assertEqual(normalize_birth_country('Minnesota'), 'United States')
        self.assertEqual(normalize_birth_country('Newtown, Fairfield, Connecticut'), 'United States')
        self.assertEqual(normalize_birth_country('Colonial America'), 'United States')
        # Other modern nations
        self.assertEqual(normalize_birth_country('Bern, Switzerland'), 'Switzerland')
        self.assertEqual(normalize_birth_country('Paris, Île-de-France, France'), 'France')
        self.assertEqual(normalize_birth_country('Brussels, Belgium'), 'Belgium')
        self.assertEqual(normalize_birth_country('New Brunswick, Canada'), 'Canada')
        # Custom plugin extra_region_rules
        extra = {'Hungary': ('tolna', 'baranya'), 'Germany': ('samplevillage',)}
        self.assertEqual(
            normalize_birth_country('SAMPLEVILLE, TOLNA COUNTY, AUSTRIA-HUNGARY', extra_region_rules=extra),
            'Hungary',
        )
        self.assertEqual(
            normalize_birth_country('SampleVillage, Poland', extra_region_rules=extra),
            'Germany',
        )
        self.assertIsNone(normalize_birth_country(''))
        self.assertIsNone(normalize_birth_country(None))

    def test_lob_tag_codes_and_sync_idempotency(self):
        from .geo import birth_country_to_lob_tag_name, sync_land_of_birth_tags

        self.assertEqual(birth_country_to_lob_tag_name('Germany'), 'lob::ger')
        self.assertEqual(birth_country_to_lob_tag_name('United States'), 'lob::usa')
        self.assertEqual(birth_country_to_lob_tag_name('England'), 'lob::eng')
        self.assertEqual(birth_country_to_lob_tag_name('Switzerland'), 'lob::swi')
        self.assertEqual(birth_country_to_lob_tag_name('Scotland'), 'lob::sco')
        self.assertEqual(birth_country_to_lob_tag_name('Ireland'), 'lob::ire')
        self.assertEqual(birth_country_to_lob_tag_name('France'), 'lob::fra')
        self.assertEqual(birth_country_to_lob_tag_name('Hungary'), 'lob::hun')
        self.assertIsNone(birth_country_to_lob_tag_name(None))

        summary1 = sync_land_of_birth_tags(self.tree)
        self.assertIn('lob::ger', summary1['counts_by_tag'])
        self.assertIn('lob::usa', summary1['counts_by_tag'])
        self.assertIn('lob::eng', summary1['counts_by_tag'])

        lob_group = TagGroup.objects.get(tree=self.tree, slug='land-of-birth')
        self.assertEqual(lob_group.prefix, 'lob')
        self.assertTrue(lob_group.is_exclusive)

        lob_ger = Tag.objects.get(tree=self.tree, slug='lob-ger')
        self.assertEqual(lob_ger.name, 'lob::ger')
        self.assertEqual(lob_ger.label, 'Germany')
        self.assertEqual(lob_ger.group_id, lob_group.id)
        friedrich = self.find_person('Friedrich', 'Miller', 1843)
        self.assertTrue(TagMembership.objects.filter(person=friedrich, tag=lob_ger).exists())

        summary2 = sync_land_of_birth_tags(self.tree)
        self.assertEqual(summary2['tags_created'], 0)
        self.assertEqual(summary2['memberships_created'], 0)
        self.assertEqual(summary2['memberships_removed'], 0)

    def test_tree_fan_view_renders_ancestors_json(self):
        from .geo import sync_land_of_birth_tags
        from .surname_origin import sync_surname_origin_tags
        from .views import tree_fan_view

        sync_land_of_birth_tags(self.tree)
        sync_surname_origin_tags(self.tree)

        fan_url = self.tree.get_fan_url()
        self.assertEqual(resolve(fan_url).url_name, 'tree.fan')
        self.assertEqual(resolve(self.tree.root_person.get_fan_url()).url_name, 'person.fan')

        req = RequestFactory().get(fan_url)
        req.user = self.tree.owner
        resp = tree_fan_view(req, self.tree.slug)
        self.assertEqual(resp.status_code, 200)

        html = resp.content.decode('utf-8')
        self.assertIn('id="fan-color-menu"', html)
        self.assertIn('data-color="quadrant"', html)
        self.assertIn('id="fan-gen-menu"', html)
        self.assertIn('id="fan-angle-menu"', html)
        self.assertIn('data-angle="360"', html)
        self.assertIn('id="fan-zoom-in"', html)
        self.assertIn('id="fan-zoom-out"', html)

        payload = self._extract_fan_json(resp)
        self.assertEqual(payload['root']['id'], self.tree.root_person.id)
        self.assertTrue(payload['is_root_person'])
        self.assertGreaterEqual(payload['max_level'], 5)
        by_index = {n['index']: n for n in payload['nodes']}
        self.assertIn(1, by_index)
        self.assertIn(2, by_index)
        self.assertIn(3, by_index)
        self.assertIn('tag_ids', by_index[1])
        self.assertIn('tag_groups', payload)
        group_slugs = {g['slug'] for g in payload['tag_groups']}
        self.assertIn('land-of-birth', group_slugs)
        self.assertIn('surname-origin', group_slugs)
        self.assertIn('tags', payload)
        tag_by_slug = {t['slug']: t for t in payload['tags']}
        self.assertIn('lob-ger', tag_by_slug)
        self.assertEqual(tag_by_slug['lob-ger']['label'], 'Germany')
        self.assertIn('sur-ger', tag_by_slug)
        self.assertEqual(tag_by_slug['sur-ger']['label'], 'Germany')
        lob_ger_id = tag_by_slug['lob-ger']['id']
        self.assertTrue(any(lob_ger_id in n['tag_ids'] for n in payload['nodes']))
        self.assertEqual(by_index[1]['url'], self.tree.root_person.get_absolute_url())
        self.assertEqual(by_index[2]['fan_url'], reverse('trees:person.fan', args=[self.tree.slug, by_index[2]['id']]))

    def test_person_fan_view_roots_on_selected_person(self):
        from .views import person_fan_view

        person = self.find_person('Friedrich', 'Miller', 1843)
        req = RequestFactory().get(person.get_fan_url())
        req.user = self.tree.owner
        resp = person_fan_view(req, self.tree.slug, person.id)
        self.assertEqual(resp.status_code, 200)

        payload = self._extract_fan_json(resp)
        self.assertEqual(payload['root']['id'], person.id)
        self.assertFalse(payload['is_root_person'])
        by_index = {n['index']: n for n in payload['nodes']}
        self.assertEqual(by_index[1]['id'], person.id)
        self.assertIn(2, by_index)
        self.assertIn(3, by_index)

    def test_fan_view_privacy_and_access_control(self):
        from .views import tree_fan_view

        other_user = User.objects.create_user(
            username='fan_viewer',
            email='fan_viewer@example.com',
            password='password123',
        )

        self.tree.visibility = Visibility.PRIVATE
        self.tree.save()
        req = RequestFactory().get(self.tree.get_fan_url())
        req.user = other_user
        with override_settings(DEBUG=False):
            with self.assertRaises(Http404):
                tree_fan_view(req, self.tree.slug)

        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()
        father = self.find_person('David', 'Miller')
        father.visibility = Visibility.PRIVATE
        father.save()
        with override_settings(DEBUG=False):
            resp = tree_fan_view(req, self.tree.slug)
        self.assertEqual(resp.status_code, 200)
        payload = self._extract_fan_json(resp)
        by_index = {n['index']: n for n in payload['nodes']}
        self.assertTrue(by_index[2]['private'])
        self.assertEqual(by_index[2]['name'], 'Private')
        self.assertEqual(by_index[2]['tag_ids'], [])
        self.assertIsNone(by_index[2]['url'])
        self.assertIsNone(by_index[2]['fan_url'])
        self.assertFalse(by_index[3]['private'])
        self.assertIsNotNone(by_index[3]['url'])

    def test_fan_view_empty_tree_without_root_person(self):
        from .views import tree_fan_view

        empty_tree = Tree.objects.create(
            owner=self.tree.owner,
            name='Empty Fan Test Tree',
            visibility=Visibility.PUBLIC,
        )
        req = RequestFactory().get(empty_tree.get_fan_url())
        req.user = self.tree.owner
        resp = tree_fan_view(req, empty_tree.slug)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertNotIn('id="fan-chart-data"', html)
        self.assertIn('Root Person', html)


class TagGroupAndSurnameOriginTests(BaseTest):
    def test_scoped_double_colon_naming_and_plain_underscores(self):
        group = TagGroup.objects.create(
            tree=self.tree,
            name='Religion',
            slug='religion-test',
            prefix='rel',
            is_exclusive=True,
        )

        t_luth = Tag(tree=self.tree, group=group, atid='@REL_LUTH@', name='rel::lutheran', label='Lutheran')
        t_luth.clean()
        self.assertEqual(t_luth.slug, 'rel-lutheran')
        t_luth.save()

        for bad_name, atid in (
            ('rel_catholic', '@REL_BAD1@'),
            ('rel::', '@REL_BAD2@'),
            ('rel::prot::luth', '@REL_BAD3@'),
        ):
            bad_tag = Tag(tree=self.tree, group=group, atid=atid, name=bad_name)
            with self.assertRaises(ValidationError):
                bad_tag.clean()

        bad_plain = Tag(tree=self.tree, group=None, atid='@PLAIN_BAD@', name='foo::bar')
        with self.assertRaises(ValidationError):
            bad_plain.clean()

        ok_plain = Tag(tree=self.tree, group=None, atid='@PLAIN_OK@', name='lob_brick_wall')
        ok_plain.clean()
        self.assertEqual(ok_plain.slug, 'lob_brick_wall')

    def test_exclusive_and_non_exclusive_tag_group_memberships(self):
        person = self.find_person('Friedrich', 'Miller', 1843)

        exc_group = TagGroup.objects.create(
            tree=self.tree,
            name='Test Exclusive',
            slug='test-exclusive',
            prefix='tex',
            is_exclusive=True,
        )
        t1 = Tag.objects.create(tree=self.tree, group=exc_group, atid='@TEX1@', name='tex::one', slug='tex-one', label='One')
        t2 = Tag.objects.create(tree=self.tree, group=exc_group, atid='@TEX2@', name='tex::two', slug='tex-two', label='Two')

        exc_group.assign(person, t1)
        self.assertTrue(TagMembership.objects.filter(person=person, tag=t1).exists())

        conflict = TagMembership(person=person, tag=t2)
        with self.assertRaises(ValidationError):
            conflict.clean()

        exc_group.assign(person, t2)
        self.assertFalse(TagMembership.objects.filter(person=person, tag=t1).exists())
        self.assertTrue(TagMembership.objects.filter(person=person, tag=t2).exists())

        multi_group = TagGroup.objects.create(
            tree=self.tree,
            name='Test Multi',
            slug='test-multi',
            prefix='tmu',
            is_exclusive=False,
        )
        m1 = Tag.objects.create(tree=self.tree, group=multi_group, atid='@TMU1@', name='tmu::alpha', slug='tmu-alpha')
        m2 = Tag.objects.create(tree=self.tree, group=multi_group, atid='@TMU2@', name='tmu::beta', slug='tmu-beta')
        multi_group.assign(person, m1)
        m2_mem = TagMembership(person=person, tag=m2)
        m2_mem.clean()
        m2_mem.save()
        self.assertEqual(TagMembership.objects.filter(person=person, tag__group=multi_group).count(), 2)

    def test_surname_origin_classifier_overrides_and_fallback(self):
        from .geo import code_to_country
        from .surname_origin import (
            SURNAME_ORIGIN_OVERRIDES,
            classify_surname_origin,
            normalize_surname,
            origin_country_to_sur_tag_name,
            sync_surname_origin_tags,
        )

        # Open-source default overrides dict is clean/empty
        self.assertEqual(SURNAME_ORIGIN_OVERRIDES, {})
        self.assertEqual(code_to_country('ger'), 'Germany')
        self.assertEqual(code_to_country('eng'), 'England')
        self.assertEqual(code_to_country('swi'), 'Switzerland')
        self.assertEqual(origin_country_to_sur_tag_name('Germany'), 'sur::ger')
        self.assertEqual(origin_country_to_sur_tag_name('ger'), 'sur::ger')
        self.assertEqual(origin_country_to_sur_tag_name('eng'), 'sur::eng')
        self.assertEqual(normalize_surname('Müller'), 'muller')
        self.assertEqual(normalize_surname('Van Der Berg'), 'van der berg')

        custom_overrides = {
            'Weber': 'ger',
            'Baker': 'eng',
            'Goodrich Fitch': 'eng',
        }
        self.assertEqual(classify_surname_origin('WEBER', overrides=custom_overrides), 'ger')
        self.assertEqual(classify_surname_origin('Baker', overrides=custom_overrides), 'eng')
        self.assertEqual(classify_surname_origin('Goodrich Fitch', overrides=custom_overrides), 'eng')

        # Tier 1 overrides + Tier 2 Old-World birth fallback (New-World birth NOT inherited)
        sandbox_tree = Tree.objects.create(
            owner=self.tree.owner,
            name='Surname Origin Sandbox Tree',
            visibility=Visibility.PRIVATE,
        )
        swiss_anc = Person.objects.create(
            tree=sandbox_tree,
            gender=Gender.cached('male'),
            given_name='Hans',
            family_name='Zbinden',
            birth_date=datetime.date(1750, 1, 1),
            year_range='1750-1810',
        )
        swiss_us_desc = Person.objects.create(
            tree=sandbox_tree,
            gender=Gender.cached('male'),
            given_name='John',
            family_name='Zbinden',
            birth_date=datetime.date(1880, 1, 1),
            year_range='1880-1950',
        )
        us_only = Person.objects.create(
            tree=sandbox_tree,
            gender=Gender.cached('male'),
            given_name='Mystery',
            family_name='Unclassifiedson',
            birth_date=datetime.date(1850, 1, 1),
            year_range='1850-1910',
        )
        override_person = Person.objects.create(
            tree=sandbox_tree,
            gender=Gender.cached('male'),
            given_name='Karl',
            family_name='Weber',
            birth_date=datetime.date(1920, 1, 1),
            year_range='1920-1990',
        )
        Event.objects.create(
            tree=sandbox_tree,
            person=swiss_anc,
            event_type=EventType.cached('birth'),
            location='Bern, Switzerland',
        )
        Event.objects.create(
            tree=sandbox_tree,
            person=swiss_us_desc,
            event_type=EventType.cached('birth'),
            location='Columbus, Ohio, USA',
        )
        Event.objects.create(
            tree=sandbox_tree,
            person=us_only,
            event_type=EventType.cached('birth'),
            location='Columbus, Ohio, USA',
        )
        Event.objects.create(
            tree=sandbox_tree,
            person=override_person,
            event_type=EventType.cached('birth'),
            location='Columbus, Ohio, USA',
        )

        summary = sync_surname_origin_tags(sandbox_tree, overrides=custom_overrides)
        self.assertEqual(summary['counts_by_tag'].get('sur::ger'), 1)
        self.assertEqual(summary['counts_by_tag'].get('sur::swi'), 2)
        self.assertEqual(summary['unclassified_people'], 1)
        self.assertEqual(summary['unclassified_surnames'], [('Unclassifiedson', 1)])

        sur_swi = Tag.objects.get(tree=sandbox_tree, slug='sur-swi')
        self.assertEqual(sur_swi.name, 'sur::swi')
        self.assertEqual(sur_swi.label, 'Switzerland')
        self.assertTrue(TagMembership.objects.filter(person=swiss_us_desc, tag=sur_swi).exists())
        self.assertFalse(TagMembership.objects.filter(person=us_only).exists())

        summary2 = sync_surname_origin_tags(sandbox_tree, overrides=custom_overrides)
        self.assertEqual(summary2['tags_created'], 0)
        self.assertEqual(summary2['memberships_created'], 0)
        self.assertEqual(summary2['memberships_removed'], 0)

    def test_tag_index_and_detail_views_show_groups(self):
        from .geo import sync_land_of_birth_tags
        from .surname_origin import sync_surname_origin_tags
        from .views import tag_detail_view, tag_index_view

        sync_land_of_birth_tags(self.tree)
        sync_surname_origin_tags(self.tree)

        req = RequestFactory().get(reverse('trees:tag.index', args=[self.tree.slug]))
        req.user = self.tree.owner
        resp = tag_index_view(req, self.tree.slug)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('Land of Birth', html)
        self.assertIn('Origin of Surname', html)
        self.assertIn('lob::*', html)
        self.assertIn('sur::*', html)
        self.assertIn('?color=group:land-of-birth', html)
        self.assertIn('?color=group:surname-origin', html)

        detail_resp = tag_detail_view(req, self.tree.slug, 'sur-ger')
        self.assertEqual(detail_resp.status_code, 200)
        detail_html = detail_resp.content.decode('utf-8')
        self.assertIn('sur::ger', detail_html)
        self.assertIn('Germany', detail_html)
        self.assertIn('?color=group:surname-origin', detail_html)


class TreePermissionsTests(BaseTest):
    def _with_messages(self, request):
        request.session = {}
        request._messages = FallbackStorage(request)
        return request

    def test_django_has_perm_object_level_backend(self):
        owner = User.objects.create_user(username='perm_owner', email='perm_owner@example.com', password='password123')
        viewer = User.objects.create_user(username='perm_viewer', email='perm_viewer@example.com', password='password123')
        restricted_viewer = User.objects.create_user(username='perm_restricted', email='perm_restricted@example.com', password='password123')
        editor = User.objects.create_user(username='perm_editor', email='perm_editor@example.com', password='password123')
        stranger = User.objects.create_user(username='perm_stranger', email='perm_stranger@example.com', password='password123')

        private_tree = Tree.objects.create(owner=owner, name='Private Permissions Tree', visibility=Visibility.PRIVATE)
        public_person = Person.objects.create(
            tree=private_tree,
            gender=Gender.cached('male'),
            given_name='Public',
            family_name='Ancestor',
            visibility=Visibility.PUBLIC,
        )
        private_person = Person.objects.create(
            tree=private_tree,
            gender=Gender.cached('female'),
            given_name='Living',
            family_name='Relative',
            visibility=Visibility.PRIVATE,
        )
        event = Event.objects.create(tree=private_tree, person=public_person, event_type=EventType.cached('birth'))
        private_event = Event.objects.create(tree=private_tree, person=private_person, event_type=EventType.cached('birth'))

        TreeAccess.objects.create(tree=private_tree, user=viewer, role=TreeAccessRole.cached('viewer'), can_view_private=True)
        TreeAccess.objects.create(tree=private_tree, user=restricted_viewer, role=TreeAccessRole.cached('viewer'), can_view_private=False)
        TreeAccess.objects.create(tree=private_tree, user=editor, role=TreeAccessRole.cached('editor'), can_view_private=True)

        self.assertTrue(owner.has_perm('trees.view_tree', private_tree))
        self.assertTrue(owner.has_perm('trees.change_tree', private_tree))
        self.assertTrue(owner.has_perm('trees.delete_tree', private_tree))
        self.assertTrue(owner.has_perm('trees.add_treeaccess', private_tree))
        self.assertTrue(owner.has_perm('trees.change_person', public_person))
        self.assertTrue(owner.has_perm('trees.view_person', private_person))

        self.assertTrue(viewer.has_perm('trees.view_tree', private_tree))
        self.assertTrue(viewer.has_perm('trees.view_person', public_person))
        self.assertTrue(viewer.has_perm('trees.view_person', private_person))
        self.assertTrue(viewer.has_perm('trees.view_event', event))
        self.assertTrue(viewer.has_perm('trees.view_event', private_event))
        self.assertFalse(viewer.has_perm('trees.change_person', public_person))
        self.assertFalse(viewer.has_perm('trees.add_person', private_tree))
        self.assertFalse(viewer.has_perm('trees.change_tree', private_tree))
        self.assertFalse(viewer.has_perm('trees.delete_tree', private_tree))

        self.assertTrue(restricted_viewer.has_perm('trees.view_tree', private_tree))
        self.assertTrue(restricted_viewer.has_perm('trees.view_person', public_person))
        self.assertFalse(restricted_viewer.has_perm('trees.view_person', private_person))
        self.assertFalse(restricted_viewer.has_perm('trees.view_event', private_event))

        self.assertTrue(editor.has_perm('trees.view_tree', private_tree))
        self.assertTrue(editor.has_perm('trees.view_person', private_person))
        self.assertTrue(editor.has_perm('trees.add_person', private_tree))
        self.assertTrue(editor.has_perm('trees.change_person', public_person))
        self.assertTrue(editor.has_perm('trees.delete_event', event))
        self.assertFalse(editor.has_perm('trees.change_tree', private_tree))
        self.assertFalse(editor.has_perm('trees.delete_tree', private_tree))
        self.assertFalse(editor.has_perm('trees.add_treeaccess', private_tree))

        self.assertFalse(stranger.has_perm('trees.view_tree', private_tree))
        self.assertFalse(stranger.has_perm('trees.view_person', public_person))
        self.assertFalse(stranger.has_perm('trees.change_person', public_person))

    def test_viewer_and_editor_views(self):
        from .views import (
            person_add_view,
            person_auto_script,
            person_change_view,
            person_detail_view,
            source_add_view,
            tag_detail_view,
            tree_access_view,
            tree_change_view,
            tree_delete_view,
            tree_detail_view,
            tree_fan_view,
            tree_index_view,
            tree_search_view,
        )

        viewer_user = User.objects.create_user(username='sample_viewer', email='viewer@example.com', password='password123')
        editor = User.objects.create_user(username='tree_editor_user', email='editor@example.com', password='password123')
        stranger = User.objects.create_user(username='tree_stranger_user', email='stranger@example.com', password='password123')

        self.tree.visibility = Visibility.PRIVATE
        self.tree.save()

        grant = TreeAccess.objects.create(
            tree=self.tree,
            user=viewer_user,
            role=TreeAccessRole.cached('viewer'),
            can_view_private=True,
        )
        TreeAccess.objects.create(
            tree=self.tree,
            user=editor,
            role=TreeAccessRole.cached('editor'),
            can_view_private=True,
        )

        target_person = self.find_person('Friedrich', 'Miller', 1843)
        private_person = self.find_person('David', 'Miller')
        private_person.visibility = Visibility.PRIVATE
        private_person.save()

        tag = Tag.objects.create(tree=self.tree, name='PrivTestTag', slug='privtesttag')
        TagMembership.objects.create(tag=tag, person=target_person)
        TagMembership.objects.create(tag=tag, person=private_person)

        with override_settings(DEBUG=True):
            req = RequestFactory().get(reverse('trees:tree.index'))
            req.user = viewer_user
            resp = tree_index_view(req)
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode('utf-8')
            self.assertIn('Shared With Me', html)
            self.assertIn(self.tree.name, html)
            self.assertIn('Viewer', html)

            req_stranger = RequestFactory().get(reverse('trees:tree.index'))
            req_stranger.user = stranger
            resp_stranger = tree_index_view(req_stranger)
            self.assertNotIn(self.tree.name, resp_stranger.content.decode('utf-8'))

            req_s = RequestFactory().get(self.tree.get_absolute_url())
            req_s.user = stranger
            with self.assertRaises(Http404):
                tree_detail_view(req_s, self.tree.slug)
            with self.assertRaises(Http404):
                person_auto_script(req_s, self.tree.slug, 'male')

            req_v = RequestFactory().get(self.tree.get_absolute_url())
            req_v.user = viewer_user
            detail_resp = tree_detail_view(req_v, self.tree.slug)
            self.assertEqual(detail_resp.status_code, 200)
            detail_html = detail_resp.content.decode('utf-8')
            self.assertNotIn('Edit Tree', detail_html)
            self.assertNotIn('Delete Tree', detail_html)
            self.assertNotIn('Manage Access', detail_html)
            self.assertNotIn('Add Person', detail_html)

            self.assertEqual(person_detail_view(req_v, self.tree.slug, target_person.id).status_code, 200)
            self.assertEqual(person_detail_view(req_v, self.tree.slug, private_person.id).status_code, 200)
            self.assertEqual(tree_fan_view(req_v, self.tree.slug).status_code, 200)

            req_search = RequestFactory().get(reverse('trees:tree.search', args=[self.tree.slug]), {'q': 'David'})
            req_search.user = viewer_user
            search_resp = tree_search_view(req_search, self.tree.slug)
            self.assertIn('David', search_resp.content.decode('utf-8'))

            for fn, args in (
                (person_add_view, (self.tree.slug,)),
                (person_change_view, (self.tree.slug, target_person.id)),
                (source_add_view, (self.tree.slug,)),
                (tree_change_view, (self.tree.slug,)),
                (tree_delete_view, (self.tree.slug,)),
                (tree_access_view, (self.tree.slug,)),
            ):
                with self.assertRaises(Http404):
                    fn(req_v, *args)

            grant.can_view_private = False
            grant.save()
            with self.assertRaises(Http404):
                person_detail_view(req_v, self.tree.slug, private_person.id)
            search_resp_hidden = tree_search_view(req_search, self.tree.slug)
            self.assertNotIn(private_person.get_absolute_url(), search_resp_hidden.content.decode('utf-8'))
            tag_resp_hidden = tag_detail_view(req_v, self.tree.slug, tag.slug)
            self.assertNotIn(private_person.get_absolute_url(), tag_resp_hidden.content.decode('utf-8'))
            self.assertIn(target_person.get_absolute_url(), tag_resp_hidden.content.decode('utf-8'))
            auto_resp_hidden = person_auto_script(req_v, self.tree.slug, 'male')
            self.assertNotIn(f'"{private_person.id}"', auto_resp_hidden.content.decode('utf-8'))

            req_e = RequestFactory().get(self.tree.get_absolute_url())
            req_e.user = editor
            ed_detail_html = tree_detail_view(req_e, self.tree.slug).content.decode('utf-8')
            self.assertIn('Add Person', ed_detail_html)
            self.assertNotIn('Edit Tree', ed_detail_html)
            self.assertNotIn('Manage Access', ed_detail_html)
            self.assertEqual(person_add_view(req_e, self.tree.slug).status_code, 200)
            self.assertEqual(person_change_view(req_e, self.tree.slug, target_person.id).status_code, 200)
            self.assertEqual(source_add_view(req_e, self.tree.slug).status_code, 200)
            for fn, args in (
                (tree_change_view, (self.tree.slug,)),
                (tree_delete_view, (self.tree.slug,)),
                (tree_access_view, (self.tree.slug,)),
            ):
                with self.assertRaises(Http404):
                    fn(req_e, *args)

    def test_tree_access_management_view(self):
        from .views import tree_access_view

        invitee = User.objects.create_user(username='NewGuest', email='newguest@example.com', password='password123')
        access_url = self.tree.get_access_url()

        req = RequestFactory().get(access_url)
        req.user = self.tree.owner
        resp = tree_access_view(req, self.tree.slug)
        self.assertEqual(resp.status_code, 200)

        post_add = self._with_messages(RequestFactory().post(access_url, {
            'action': 'add',
            'username': 'newguest',
            'role': 'viewer',
            'can_view_private': 'on',
        }))
        post_add.user = self.tree.owner
        resp_add = tree_access_view(post_add, self.tree.slug)
        self.assertEqual(resp_add.status_code, 302)
        grant = TreeAccess.objects.get(tree=self.tree, user=invitee)
        self.assertEqual(grant.role_code, 'viewer')
        self.assertTrue(grant.can_view_private)

        post_upd = self._with_messages(RequestFactory().post(access_url, {
            'action': 'update',
            'access_id': str(grant.id),
            'role': 'editor',
        }))
        post_upd.user = self.tree.owner
        resp_upd = tree_access_view(post_upd, self.tree.slug)
        self.assertEqual(resp_upd.status_code, 302)
        grant.refresh_from_db()
        self.assertEqual(grant.role_code, 'editor')
        self.assertTrue(grant.can_view_private)

        post_rev = self._with_messages(RequestFactory().post(access_url, {
            'action': 'revoke',
            'access_id': str(grant.id),
        }))
        post_rev.user = self.tree.owner
        resp_rev = tree_access_view(post_rev, self.tree.slug)
        self.assertEqual(resp_rev.status_code, 302)
        self.assertFalse(TreeAccess.objects.filter(tree=self.tree, user=invitee).exists())

        post_owner = self._with_messages(RequestFactory().post(access_url, {
            'action': 'add',
            'username': self.tree.owner.username,
            'role': 'viewer',
        }))
        post_owner.user = self.tree.owner
        resp_owner = tree_access_view(post_owner, self.tree.slug)
        self.assertEqual(resp_owner.status_code, 200)
        self.assertIn('already has full access', resp_owner.content.decode('utf-8'))


class ImportPluginAndCommandsTests(BaseTest):
    SAMPLE_GEDCOM = (
        "0 HEAD\n"
        "1 SOUR TreeHosterTest\n"
        "2 _TREE Plugin Demo Tree\n"
        "0 @I1@ INDI\n"
        "1 NAME Johann /Sampleman/\n"
        "2 GIVN Johann\n"
        "2 SURN Sampleman\n"
        "1 SEX M\n"
        "1 BIRT\n"
        "2 DATE 10 May 1850\n"
        "2 PLAC OldVillage, Province\n"
        "0 @I2@ INDI\n"
        "1 NAME Anna /Kovacs/\n"
        "2 GIVN Anna\n"
        "2 SURN Kovacs\n"
        "1 SEX F\n"
        "1 BIRT\n"
        "2 DATE 12 Jun 1852\n"
        "2 PLAC SampleTown, Tolna County, Austria-Hungary\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 WIFE @I2@\n"
        "0 TRLR\n"
    )

    def test_external_plugin_discovery_hooks_and_fixture_resolution(self):
        from trees.importers.base import load_plugins, resolve_fixture_paths
        from trees.importers.gedcom import run_import_pipeline

        guest = User.objects.create_user(username='plugin_guest', email='guest@example.com', password='password123')

        with tempfile.TemporaryDirectory() as tmp_dir:
            data_dir = Path(tmp_dir)
            (data_dir / 'fixtures').mkdir()
            (data_dir / 'fixtures' / 'user.json').write_text('[]', encoding='utf-8')
            ged_path = data_dir / 'demo.ged'
            ged_path.write_text(self.SAMPLE_GEDCOM, encoding='utf-8')

            plugin_code = """
from pathlib import Path
from django.contrib.auth import get_user_model
from trees.importers.base import GedcomImportJob, ImportPlugin
from trees.models import TreeAccess, TreeAccessRole

User = get_user_model()
DATA_DIR = Path(__file__).resolve().parent

class DemoPlugin(ImportPlugin):
    def get_import_jobs(self, context):
        return [GedcomImportJob(gedcom_path=DATA_DIR / 'demo.ged', owner_username='sample_owner')]

    def preprocess_gedcom_text(self, text, job, context):
        return text.replace('OldVillage, Province', 'Berlin, Germany')

    def get_geo_region_rules(self, job, context):
        return {'Hungary': ('tolna',)}

    def get_surname_origin_overrides(self, job, context):
        return {'Sampleman': 'eng'}

    def post_import_tree(self, tree, people, job, context):
        guest = User.objects.get(username='plugin_guest')
        TreeAccess.objects.create(
            tree=tree,
            user=guest,
            role=TreeAccessRole.cached('viewer'),
            can_view_private=True,
        )
"""
            (data_dir / 'importer.py').write_text(plugin_code, encoding='utf-8')

            # 1. Auto-discovery of <data_dir>/importer.py
            plugins = load_plugins(data_dir=data_dir)
            self.assertEqual(len(plugins), 1)

            # 2. Fixture resolution: overrides user.json from data_dir, falls back to group.json in BASE_DIR
            resolved = dict(resolve_fixture_paths(plugins=plugins, data_dir=data_dir))
            self.assertEqual(resolved['user'].resolve(), (data_dir / 'fixtures' / 'user.json').resolve())
            self.assertEqual(resolved['group'].name, 'group.json')

            # 3. Full pipeline executes preprocess, geo rules, surname overrides, and post_import_tree
            out = io.StringIO()
            trees = run_import_pipeline(data_dir=data_dir, stdout=out)
            self.assertEqual(len(trees), 1)
            imported = trees[0]
            self.assertEqual(imported.name, 'Plugin Demo Tree')

            johann = imported.find_person('Johann', 'Sampleman')
            anna = imported.find_person('Anna', 'Kovacs')
            self.assertEqual(johann.event_set.get(event_type_code='birth').location, 'Berlin, Germany')
            self.assertTrue(johann.tag_set.filter(name='lob::ger').exists())
            self.assertTrue(johann.tag_set.filter(name='sur::eng').exists())
            self.assertTrue(anna.tag_set.filter(name='lob::hun').exists())
            self.assertTrue(TreeAccess.objects.filter(tree=imported, user=guest, role_code='viewer').exists())

    def test_management_commands_seed_enums_clear_cache_import_tree_and_dump_fixtures(self):
        out = io.StringIO()
        call_command('seed_enums', stdout=out)
        self.assertIn('0 new rows', out.getvalue())

        out_cache = io.StringIO()
        call_command('clear_cache', stdout=out_cache)
        self.assertIn('Cleared caches', out_cache.getvalue())

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            ged_path = tmp_path / 'standalone.ged'
            ged_path.write_text(self.SAMPLE_GEDCOM, encoding='utf-8')

            out_imp = io.StringIO()
            with override_settings(TREEHOSTER_DATA_DIR='', TREEHOSTER_IMPORTER=''):
                call_command(
                    'import_tree',
                    gedcom=str(ged_path),
                    owner='sample_owner',
                    tree_name='Standalone CLI Tree',
                    stdout=out_imp,
                )
            self.assertTrue(Tree.objects.filter(name='Standalone CLI Tree').exists())

            dump_dir = tmp_path / 'dumped'
            out_dump = io.StringIO()
            call_command('dump_fixtures', output_dir=str(dump_dir), models=['auth.user'], stdout=out_dump)
            dumped_file = dump_dir / 'user.json'
            self.assertTrue(dumped_file.is_file())
            self.assertIn('sample_owner', dumped_file.read_text(encoding='utf-8'))


class MediaDeploymentTests(BaseTest):
    def _create_citation_image_record(self, filename):
        source = Source.objects.create(
            tree=self.tree,
            source_type=SourceType.cached('church_register'),
            name=f'Test Source {filename}',
        )
        citation = Citation.objects.create(
            tree=self.tree,
            source=source,
            label=source.name,
            external_key=f'media-test-{filename}',
        )
        img = CitationImage(
            citation=citation,
            original_filename=filename,
            sort_order=0,
        )
        img.image.name = f'citations/{filename}'
        img.save()
        return img

    def test_collect_referenced_only_all_files_idempotency_and_delete(self):
        from trees.importers.base import MediaSource
        from trees.importers.media import collect_media_to_local, verify_media_integrity

        self._create_citation_image_record('matched_scan.jpg')

        with tempfile.TemporaryDirectory() as src_dir, tempfile.TemporaryDirectory() as media_dir:
            src_path = Path(src_dir)
            media_path = Path(media_dir)
            (src_path / 'matched_scan.jpg').write_bytes(b'matched-jpg-bytes')
            (src_path / 'unmatched_scan.jpg').write_bytes(b'unmatched-jpg-bytes')
            (src_path / 'notes.txt').write_text('ignore me', encoding='utf-8')

            sources = [MediaSource(source_dir=src_path, media_subdir='citations', extensions=('.jpg',))]

            # Before collect, integrity check flags missing DB-referenced file
            self.assertEqual(verify_media_integrity(media_path), ['citations/matched_scan.jpg'])

            # Dry run copies nothing
            dry_report = collect_media_to_local(sources, media_root=media_path, referenced_only=True, dry_run=True)
            self.assertEqual(dry_report.files_copied, 1)
            self.assertFalse((media_path / 'citations' / 'matched_scan.jpg').exists())

            # Default referenced_only=True copies ONLY matched_scan.jpg
            report1 = collect_media_to_local(sources, media_root=media_path, referenced_only=True)
            self.assertEqual(report1.files_scanned, 1)
            self.assertEqual(report1.files_copied, 1)
            self.assertEqual(report1.files_unchanged, 0)
            self.assertEqual(report1.missing_db_files, [])
            self.assertTrue((media_path / 'citations' / 'matched_scan.jpg').is_file())
            self.assertFalse((media_path / 'citations' / 'unmatched_scan.jpg').exists())

            # Re-run is strictly idempotent
            report2 = collect_media_to_local(sources, media_root=media_path, referenced_only=True)
            self.assertEqual(report2.files_copied, 0)
            self.assertEqual(report2.files_unchanged, 1)

            # --all-files (referenced_only=False) copies both JPGs, skips .txt
            report_all = collect_media_to_local(sources, media_root=media_path, referenced_only=False)
            self.assertEqual(report_all.files_scanned, 2)
            self.assertEqual(report_all.files_copied, 1)
            self.assertEqual(report_all.files_unchanged, 1)
            self.assertTrue((media_path / 'citations' / 'unmatched_scan.jpg').is_file())

            # delete_extra=True prunes stale files not in expected set
            report_del = collect_media_to_local(
                sources,
                media_root=media_path,
                referenced_only=True,
                delete_extra=True,
            )
            self.assertEqual(report_del.files_deleted, 1)
            self.assertFalse((media_path / 'citations' / 'unmatched_scan.jpg').exists())
            self.assertTrue((media_path / 'citations' / 'matched_scan.jpg').is_file())

    def test_rsync_command_openrsync_compatible_and_remote_chgrp(self):
        from unittest.mock import MagicMock, patch
        from trees.importers.base import MediaDeployConfig
        from trees.importers.media import deploy_media_rsync

        with tempfile.TemporaryDirectory() as media_dir:
            media_path = Path(media_dir)
            (media_path / 'citations').mkdir()
            (media_path / 'citations' / 'scan1.jpg').write_bytes(b'abc')

            config = MediaDeployConfig(
                backend='rsync',
                remote_host='192.0.2.10',
                remote_user='deployuser',
                remote_media_dir='/var/www/example.com/media',
                ssh_port=2222,
                remote_group='webgroup',
            )

            mock_res = MagicMock(returncode=0, stdout='', stderr='')
            with patch('trees.importers.media.subprocess.run', return_value=mock_res) as mock_run:
                report = deploy_media_rsync(
                    media_path,
                    config,
                    relative_paths=['citations/scan1.jpg'],
                    dry_run=False,
                    stdout=io.StringIO(),
                )

            self.assertEqual(report.files_deployed, 1)
            self.assertEqual(report.remote_target, 'deployuser@192.0.2.10:/var/www/example.com/media')
            self.assertEqual(report.warnings, [])
            self.assertEqual(mock_run.call_count, 2)

            rsync_argv = mock_run.call_args_list[0].args[0]
            self.assertEqual(rsync_argv[0], 'rsync')
            self.assertTrue(any(a.startswith('--files-from=') for a in rsync_argv))
            self.assertTrue(any(a.startswith('--chmod=') for a in rsync_argv))
            self.assertFalse(any(a.startswith('--chown') for a in rsync_argv))
            self.assertIn('ssh -p 2222', rsync_argv)
            self.assertEqual(rsync_argv[-1], 'deployuser@192.0.2.10:/var/www/example.com/media/')

            chgrp_argv = mock_run.call_args_list[1].args[0]
            self.assertEqual(chgrp_argv[:3], ['ssh', '-p', '2222'])
            self.assertEqual(chgrp_argv[3], 'deployuser@192.0.2.10')
            self.assertIn('chgrp -R webgroup /var/www/example.com/media', chgrp_argv[4])

    def test_custom_plugin_media_hooks_and_deploy_media_command(self):
        self._create_citation_image_record('plugin_scan.jpg')

        with tempfile.TemporaryDirectory() as tmp_dir, tempfile.TemporaryDirectory() as media_dir:
            data_dir = Path(tmp_dir)
            (data_dir / 'scans').mkdir()
            (data_dir / 'scans' / 'plugin_scan.jpg').write_bytes(b'plugin-bytes')

            plugin_code = """
from pathlib import Path
from trees.importers.base import ImportPlugin, MediaDeployConfig, MediaSource
from trees.importers.media import MediaDeployReport

DATA_DIR = Path(__file__).resolve().parent

class CustomMediaPlugin(ImportPlugin):
    def get_media_sources(self, context):
        return [MediaSource(source_dir=DATA_DIR / 'scans', media_subdir='citations', extensions=('.jpg',))]

    def get_media_deploy_config(self, context):
        return MediaDeployConfig(backend='s3', remote_media_dir='s3://example-bucket/media')

    def deploy_media(self, media_root, config, relative_paths, context):
        return MediaDeployReport(
            mode='remote:s3',
            media_root=media_root,
            remote_target=config.remote_media_dir,
            dry_run=bool(context.options.get('dry_run')),
            referenced_only=relative_paths is not None,
            files_deployed=len(relative_paths or []),
        )

    def post_deploy_media(self, report, context):
        report.warnings.append('post_hook_ran')
"""
            (data_dir / 'importer.py').write_text(plugin_code, encoding='utf-8')

            with override_settings(MEDIA_ROOT=media_dir, TREEHOSTER_DATA_DIR=str(data_dir), TREEHOSTER_IMPORTER=''):
                # 1. --check reports missing file before deploy
                out_chk1 = io.StringIO()
                call_command('deploy_media', check=True, stdout=out_chk1)
                self.assertIn('Missing in MEDIA_ROOT (1)', out_chk1.getvalue())

                # 2. --remote collects locally and invokes custom plugin deploy_media + post_deploy_media
                out_dep = io.StringIO()
                call_command('deploy_media', remote=True, stdout=out_dep)
                output = out_dep.getvalue()
                self.assertIn('s3://example-bucket/media', output)
                self.assertIn('post_hook_ran', output)
                self.assertIn('Media deployment (remote:s3) complete', output)
                self.assertTrue((Path(media_dir) / 'citations' / 'plugin_scan.jpg').is_file())

                # 3. --check now reports clean
                out_chk2 = io.StringIO()
                call_command('deploy_media', check=True, stdout=out_chk2)
                self.assertIn('All DB-referenced media files exist in MEDIA_ROOT', out_chk2.getvalue())


class RootScopeAndPruningTests(BaseTest):
    def test_classify_tree_scope_all_upstream_downstream(self):
        from trees.subtree import classify_tree_scope, compute_generation_offset

        alex = self.find_person('Alex', 'Miller')
        david = self.find_person('David', 'Miller')
        claire = self.find_person('Claire', 'Weber')
        george = self.find_person('George', 'Weber')
        selma = self.find_person('Selma', 'Klein')
        heinrich = self.find_person('Heinrich', 'Klein')
        victor = self.find_person('Victor', 'Klein')
        otto = self.find_person('Otto', 'Klein')

        unrelated = self._create_person(self.tree, 'Unrelated', 'Stranger', 'male', 1890, 1950)

        # ALL includes everyone
        inc_all, exc_all = classify_tree_scope(self.tree, selma, RootScope.ALL)
        self.assertEqual(exc_all, set())
        self.assertIn(alex.id, inc_all)
        self.assertIn(unrelated.id, inc_all)

        # UPSTREAM from Selma Klein (Gen 2 grandmother) includes her, her ancestors, her brother Victor, and collaterals;
        # excludes her spouse George, daughter Claire, son-in-law David, grandson Alex, and unrelated stranger
        inc_up, exc_up = classify_tree_scope(self.tree, selma, RootScope.UPSTREAM)
        self.assertIn(selma.id, inc_up)
        self.assertIn(heinrich.id, inc_up)
        self.assertIn(victor.id, inc_up)
        self.assertIn(otto.id, inc_up)
        self.assertIn(george.id, exc_up)
        self.assertIn(claire.id, exc_up)
        self.assertIn(david.id, exc_up)
        self.assertIn(alex.id, exc_up)
        self.assertIn(unrelated.id, exc_up)

        # DOWNSTREAM from Selma includes Selma, spouse George, child Claire, spouse David, grandchild Alex;
        # excludes Selma's parents/ancestors, brother Victor, and unrelated stranger
        inc_down, exc_down = classify_tree_scope(self.tree, selma, RootScope.DOWNSTREAM)
        self.assertIn(selma.id, inc_down)
        self.assertIn(george.id, inc_down)
        self.assertIn(claire.id, inc_down)
        self.assertIn(david.id, inc_down)
        self.assertIn(alex.id, inc_down)
        self.assertIn(heinrich.id, exc_down)
        self.assertIn(victor.id, exc_down)
        self.assertIn(otto.id, exc_down)
        self.assertIn(unrelated.id, exc_down)

        # Generation offset math
        self.assertEqual(compute_generation_offset(self.tree, selma, alex), 2)
        self.assertEqual(compute_generation_offset(self.tree, heinrich, alex), 3)
        self.assertEqual(compute_generation_offset(self.tree, selma, selma), 0)
        self.assertIsNone(compute_generation_offset(self.tree, selma, unrelated))

    def test_runtime_hiding_and_anonymous_public_access(self):
        from django.test import Client

        alex = self.find_person('Alex', 'Miller')
        claire = self.find_person('Claire', 'Weber')
        george = self.find_person('George', 'Weber')
        selma = self.find_person('Selma', 'Klein')

        self.tree.visibility = Visibility.PUBLIC
        self.tree.root_person = selma
        self.tree.root_scope = RootScope.UPSTREAM
        self.tree.save()
        self.tree.update_person_visibility()
        self.tree.update_direct_ancestors()

        # Tag attached to both visible (Selma) and hidden (Claire)
        tag = Tag.objects.create(tree=self.tree, atid='T_SCOPE', name='ScopeTest', slug='scopetest')
        TagMembership.objects.create(person=selma, tag=tag)
        TagMembership.objects.create(person=claire, tag=tag)

        # Citation attached to both visible (Selma) and hidden (Claire) + hidden birth event
        src = Source.objects.create(tree=self.tree, name='Scope Register')
        cite = Citation.objects.create(tree=self.tree, source=src, label='Scope Entry')
        PersonCitation.objects.create(person=selma, citation=cite, citation_role_code='subject')
        PersonCitation.objects.create(person=claire, citation=cite, citation_role_code='mentioned')
        claire_birth = Event.objects.filter(person=claire, event_type_code='birth').first()
        EventCitation.objects.create(event=claire_birth, citation=cite)

        selma_george_fam = FamilyMembership.objects.filter(
            person=george,
            role_code='father',
        ).first().family
        marr_evt = Event.objects.create(
            tree=self.tree,
            family=selma_george_fam,
            event_type_code='marriage',
            date_text='1935',
            date=datetime.date(1935, 6, 1),
            location='Secret Chapel',
        )
        EventCitation.objects.create(event=marr_evt, citation=cite)

        client = Client()

        # Public tree detail works anonymously, shows Root Person, hides Me (Alex)
        resp_tree = client.get(self.tree.get_absolute_url())
        self.assertEqual(resp_tree.status_code, 200)
        tree_html = resp_tree.content.decode('utf-8')
        self.assertIn('Selma Klein', tree_html)
        self.assertNotIn('Alex Miller', tree_html)

        # Selma's detail page works anonymously and leaks ZERO hidden family/children/marriage
        resp_selma = client.get(selma.get_absolute_url())
        self.assertEqual(resp_selma.status_code, 200)
        m_html = resp_selma.content.decode('utf-8')
        self.assertIn('Heinrich Klein', m_html)
        self.assertNotIn('Claire Weber', m_html)
        self.assertNotIn('George Weber', m_html)
        self.assertNotIn('Alex Miller', m_html)
        self.assertNotIn('Secret Chapel', m_html)

        # Direct URLs to hidden people, hidden family, hidden events return 404
        self.assertEqual(client.get(claire.get_absolute_url()).status_code, 404)
        self.assertEqual(client.get(alex.get_absolute_url()).status_code, 404)
        self.assertEqual(client.get(selma_george_fam.get_absolute_url()).status_code, 404)
        self.assertEqual(client.get(claire_birth.get_absolute_url()).status_code, 404)
        self.assertEqual(client.get(marr_evt.get_absolute_url()).status_code, 404)

        # Search does not leak hidden people or hidden marriage locations
        resp_search = client.get(reverse('trees:tree.search', args=[self.tree.slug]), {'q': 'Claire'})
        self.assertEqual(resp_search.status_code, 200)
        self.assertNotIn(claire.get_absolute_url(), resp_search.content.decode('utf-8'))
        resp_search_loc = client.get(reverse('trees:tree.search', args=[self.tree.slug]), {'q': 'Secret'})
        self.assertEqual(resp_search_loc.status_code, 200)
        self.assertNotIn('Secret Chapel', resp_search_loc.content.decode('utf-8'))

        # Tag index filters member_count and tag detail hides Claire
        resp_tags = client.get(reverse('trees:tag.index', args=[self.tree.slug]))
        self.assertEqual(resp_tags.status_code, 200)
        resp_tag_detail = client.get(tag.get_absolute_url())
        self.assertEqual(resp_tag_detail.status_code, 200)
        tag_html = resp_tag_detail.content.decode('utf-8')
        self.assertIn(selma.get_absolute_url(), tag_html)
        self.assertIn('Selma KLEIN', tag_html)
        self.assertNotIn(claire.get_absolute_url(), tag_html)
        self.assertNotIn('Claire', tag_html)
        tag_in_ctx = [t for t in resp_tags.context['tags'] if t.id == tag.id][0]
        self.assertEqual(tag_in_ctx.member_count, 1)

        # Citation detail shows Selma but hides Claire and hidden events
        resp_cite = client.get(cite.get_absolute_url())
        self.assertEqual(resp_cite.status_code, 200)
        cite_html = resp_cite.content.decode('utf-8')
        self.assertIn('Selma Klein', cite_html)
        self.assertNotIn('Claire Weber', cite_html)
        self.assertNotIn('Secret Chapel', cite_html)

        # Fan Chart & Tafel work anonymously
        self.assertEqual(client.get(self.tree.get_fan_url()).status_code, 200)
        self.assertEqual(client.get(selma.get_tafel_url()).status_code, 200)

        # Write views remain login-protected
        resp_write = client.get(reverse('trees:person.add', args=[self.tree.slug]))
        self.assertEqual(resp_write.status_code, 302)
        self.assertIn('/login/', resp_write['Location'])

        # Private tree returns 404 to anonymous visitors
        self.tree.visibility = Visibility.PRIVATE
        self.tree.save()
        self.assertEqual(client.get(self.tree.get_absolute_url()).status_code, 404)

    def test_build_time_pruning_and_me_generation_offset(self):
        from django.test import Client
        from trees.importers.gedcom import TreeBuilder

        gedcom_text = (
            '0 HEAD\n'
            '1 SOUR TEST\n'
            '2 _TREE Pruned Showcase\n'
            '0 @I1@ INDI\n'
            '1 NAME Alex /Miller/\n'
            '2 GIVN Alex\n'
            '2 SURN Miller\n'
            '1 SEX M\n'
            '1 BIRT\n'
            '2 DATE 1980\n'
            '0 @I2@ INDI\n'
            '1 NAME David /Miller/\n'
            '2 GIVN David\n'
            '2 SURN Miller\n'
            '1 SEX M\n'
            '1 BIRT\n'
            '2 DATE 1950\n'
            '0 @I3@ INDI\n'
            '1 NAME Margaret /Klein/\n'
            '2 GIVN Margaret\n'
            '2 SURN Klein\n'
            '1 SEX F\n'
            '1 BIRT\n'
            '2 DATE 1911\n'
            '2 PLAC Bavaria, Germany\n'
            '0 @I4@ INDI\n'
            '1 NAME Robert /Miller/\n'
            '2 GIVN Robert\n'
            '2 SURN Miller\n'
            '1 SEX M\n'
            '1 BIRT\n'
            '2 DATE 1910\n'
            '0 @I5@ INDI\n'
            '1 NAME Heinrich /Klein/\n'
            '2 GIVN Heinrich\n'
            '2 SURN Klein\n'
            '1 SEX M\n'
            '1 BIRT\n'
            '2 DATE 1884\n'
            '2 PLAC Alsace, France\n'
            '0 @F1@ FAM\n'
            '1 HUSB @I2@\n'
            '1 CHIL @I1@\n'
            '0 @F2@ FAM\n'
            '1 HUSB @I4@\n'
            '1 WIFE @I3@\n'
            '1 CHIL @I2@\n'
            '0 @F3@ FAM\n'
            '1 HUSB @I5@\n'
            '1 CHIL @I3@\n'
            '0 TRLR\n'
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            ged_path = Path(tmp_dir) / 'showcase.ged'
            ged_path.write_text(gedcom_text, encoding='utf-8')
            tree = TreeBuilder().build(
                owner=self.tree.owner,
                in_file_path=str(ged_path),
                visibility=Visibility.PUBLIC,
                root_person_spec='@I3@',
                me_person_spec='@I1@',
                root_scope=RootScope.UPSTREAM,
                prune_to_root=True,
                sync_lob=True,
                sync_surname_origin=False,
                stdout=io.StringIO(),
            )

        # Only Margaret (@I3@) and Heinrich (@I5@) remain in DB!
        remaining_atids = set(Person.objects.filter(tree=tree).values_list('atid', flat=True))
        self.assertEqual(remaining_atids, {'@I3@', '@I5@'})
        self.assertIsNone(tree.me_person)
        self.assertEqual(tree.me_generation_offset, 2)
        self.assertEqual(tree.me_gender.code, 'male')

        margaret = Person.objects.get(tree=tree, atid='@I3@')
        heinrich = Person.objects.get(tree=tree, atid='@I5@')

        # Exact "relation to me" works even with me_person physically deleted
        client = Client()
        resp_m = client.get(margaret.get_absolute_url())
        self.assertEqual(resp_m.status_code, 200)
        m_html = resp_m.content.decode('utf-8')
        self.assertIn('Her relation to me: grandmother', m_html)
        self.assertIn('My relation to her: grandson', m_html)

        resp_h = client.get(heinrich.get_absolute_url())
        self.assertEqual(resp_h.status_code, 200)
        h_html = resp_h.content.decode('utf-8')
        self.assertIn('His relation to me: great-grandfather', h_html)
        self.assertIn('My relation to him: great-grandson', h_html)

    def test_private_deployment_mode_middleware(self):
        from django.test import Client

        website = Website.get_active()
        page = Page.objects.create(
            website=website,
            slug='public-story',
            title='Public Story',
            body_html='<p>Hello</p>',
            visibility=Visibility.PUBLIC,
        )
        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()
        person = self.find_person('Selma', 'Klein')

        client = Client()
        # Public mode by default
        self.assertEqual(client.get('/').status_code, 200)
        self.assertEqual(client.get(page.get_absolute_url()).status_code, 200)

        # Mode A: REQUIRE_LOGIN setting
        with override_settings(REQUIRE_LOGIN=True):
            for path in (
                '/',
                reverse('trees:page.index'),
                page.get_absolute_url(),
                self.tree.get_absolute_url(),
                self.tree.get_fan_url(),
                person.get_absolute_url(),
            ):
                resp = client.get(path)
                self.assertEqual(resp.status_code, 302, f'Expected redirect for {path}')
                self.assertIn('/login/', resp['Location'])
            # Login page itself remains accessible
            self.assertEqual(client.get('/login/').status_code, 200)

            # Case-insensitive username login works against native auth.User
            self.assertTrue(client.login(username='SAMPLE_OWNER', password='password123'))
            self.assertEqual(client.get('/').status_code, 200)
            self.assertEqual(client.get(page.get_absolute_url()).status_code, 200)
            client.logout()

        # Mode B: Website.require_login DB flag
        website.require_login = True
        website.save()
        try:
            resp = client.get('/')
            self.assertEqual(resp.status_code, 302)
            self.assertIn('/login/', resp['Location'])
            self.assertEqual(client.get('/login/').status_code, 200)

            client.force_login(self.tree.owner)
            self.assertEqual(client.get('/').status_code, 200)
        finally:
            website.require_login = False
            website.save()


class ShowcasePagesAndMenuTests(BaseTest):
    def test_shortcodes_privacy_and_xss_sanitization(self):
        from trees.content import render_page_html

        website = Website.get_active()
        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()
        website.primary_tree = self.tree
        website.save()

        selma = self.find_person('Selma', 'Klein')
        selma.atid = 'I300'
        selma.save()

        david = self.find_person('David', 'Miller')
        david.atid = 'I200'
        david.visibility = Visibility.PRIVATE
        david.save()

        other_page = Page.objects.create(
            website=website,
            tree=self.tree,
            slug='migration-story',
            title='Migration Story',
            visibility=Visibility.PUBLIC,
        )
        private_page = Page.objects.create(
            website=website,
            tree=self.tree,
            slug='secret-notes',
            title='Secret Notes',
            visibility=Visibility.PRIVATE,
        )
        img = PageImage.objects.create(
            website=website,
            slug='homestead',
            image='pages/homestead.jpg',
            alt_text='Old Homestead',
            caption='Homestead ca. 1895',
        )

        raw = (
            '<p>Story about [[person:I300]] and [[person:@I200@|Hidden Descendant]] '
            'and [[person_by_name:Heinrich Klein 1884]].</p>'
            '<p><a href="[[person_url:I200]]">PrivLink</a> '
            '<a href="[[fan]]">View Fan</a> [[page:migration-story]] [[page:secret-notes]]</p>'
            '<img src="[[image:homestead]]" alt="Test"/>'
            '[[figure:homestead|Custom Caption]]'
            '<script>alert("xss")</script>'
            '<a href="javascript:alert(1)" onclick="evil()">Bad</a>'
        )

        # Anonymous render: public links work, private person/page masked, XSS stripped
        anon_html = render_page_html(raw, website=website, tree=self.tree, user=None)
        self.assertIn(selma.get_absolute_url(), anon_html)
        self.assertIn('Selma Klein', anon_html)
        self.assertNotIn(david.get_absolute_url(), anon_html)
        self.assertNotIn('David Miller', anon_html)
        self.assertNotIn('Hidden Descendant', anon_html)
        self.assertIn('>Private<', anon_html)
        self.assertIn('href="#"', anon_html)
        self.assertIn(self.tree.get_fan_url(), anon_html)
        self.assertIn(other_page.get_absolute_url(), anon_html)
        self.assertNotIn(private_page.get_absolute_url(), anon_html)
        self.assertIn(img.image.url, anon_html)
        self.assertIn('Custom Caption', anon_html)
        self.assertNotIn('<script>', anon_html)
        self.assertNotIn('javascript:', anon_html)
        self.assertNotIn('onclick=', anon_html)

        # Owner render: sees private person and private page links
        owner_html = render_page_html(raw, website=website, tree=self.tree, user=self.tree.owner)
        self.assertIn(david.get_absolute_url(), owner_html)
        self.assertIn('Hidden Descendant', owner_html)
        self.assertIn(private_page.get_absolute_url(), owner_html)

    def test_custom_home_page_story_pages_related_people_and_menu(self):
        from django.test import Client

        website = Website.get_active()
        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()
        website.title = 'Klein Family Showcase'
        website.subtitle = 'Ancestry & Stories'
        website.primary_tree = self.tree
        website.save()

        selma = self.find_person('Selma', 'Klein')
        selma.atid = 'I301'
        selma.save()

        client = Client()

        # 1. Fallback Home view & default menu when no Home Page or MenuItems configured
        resp_default = client.get('/')
        self.assertEqual(resp_default.status_code, 200)
        default_html = resp_default.content.decode('utf-8')
        self.assertIn('Klein Family Showcase', default_html)
        self.assertIn(self.tree.get_fan_url(), default_html)

        # 2. Custom Home Page + Public & Private Story Pages + Footer Page
        home_page = Page.objects.create(
            website=website,
            tree=self.tree,
            slug='home',
            title='Welcome to the Klein Archive',
            body_html='<p>Featuring [[person:I301]] and our <a href="[[fan]]">Fan Chart</a>.</p>',
            visibility=Visibility.PUBLIC,
        )
        story_public = Page.objects.create(
            website=website,
            tree=self.tree,
            slug='voyage-1852',
            title='The 1852 Voyage',
            short_title='1852 Voyage',
            summary='Crossing the Atlantic',
            body_html='<p>Voyage of [[person:I301]].</p>',
            visibility=Visibility.PUBLIC,
            show_in_footer=True,
        )
        story_public.related_people.add(selma)

        story_private = Page.objects.create(
            website=website,
            tree=self.tree,
            slug='draft-notes',
            title='Draft Research Notes',
            body_html='<p>Private draft</p>',
            visibility=Visibility.PRIVATE,
        )

        website.home_page = home_page
        website.save()

        # Custom Home Page renders at / anonymously; footer renders canonical archive links (no story pages)
        resp_home = client.get('/')
        self.assertEqual(resp_home.status_code, 200)
        home_html = resp_home.content.decode('utf-8')
        self.assertIn('Welcome to the Klein Archive', home_html)
        self.assertIn(selma.get_absolute_url(), home_html)
        footer_html = home_html.split('<footer', 1)[1].split('</footer>', 1)[0]
        expected_footer_labels = [
            '>Home<',
            '>Tree<',
            '>People<',
            '>Tags<',
            '>Places<',
            '>Citations<',
            '>Sources<',
            '>Fan Chart<',
            '>Search<',
            '>Contact<',
        ]
        last_pos = -1
        for marker in expected_footer_labels:
            pos = footer_html.find(marker)
            self.assertNotEqual(pos, -1, f'Missing footer link {marker}')
            self.assertGreater(pos, last_pos, f'Footer link {marker} out of order')
            last_pos = pos
        self.assertNotIn('>Info<', footer_html)
        self.assertNotIn('1852 Voyage', footer_html)

        # Public story page works, private story page returns 404 to anonymous
        self.assertEqual(client.get(story_public.get_absolute_url()).status_code, 200)
        self.assertEqual(client.get(story_private.get_absolute_url()).status_code, 404)

        # Related story appears on Selma's person_detail_view
        resp_person = client.get(selma.get_absolute_url())
        self.assertEqual(resp_person.status_code, 200)
        self.assertIn('The 1852 Voyage', resp_person.content.decode('utf-8'))

        # 3. Custom Main Menu with dropdown + privacy filtering
        MenuItem.objects.create(
            website=website,
            label='Home',
            target_type=MenuItemTarget.HOME,
            sort_order=10,
        )
        MenuItem.objects.create(
            website=website,
            label='Fan Chart',
            target_type=MenuItemTarget.FAN,
            sort_order=20,
        )
        stories_drop = MenuItem.objects.create(
            website=website,
            label='Stories',
            target_type=MenuItemTarget.DROPDOWN,
            sort_order=30,
        )
        MenuItem.objects.create(
            website=website,
            parent=stories_drop,
            label='1852 Voyage',
            target_type=MenuItemTarget.PAGE,
            page=story_public,
            sort_order=10,
        )
        MenuItem.objects.create(
            website=website,
            parent=stories_drop,
            label='Draft Research Notes',
            target_type=MenuItemTarget.PAGE,
            page=story_private,
            sort_order=20,
        )
        private_only_drop = MenuItem.objects.create(
            website=website,
            label='Internal',
            target_type=MenuItemTarget.DROPDOWN,
            sort_order=40,
        )
        MenuItem.objects.create(
            website=website,
            parent=private_only_drop,
            label='Hidden Draft',
            target_type=MenuItemTarget.PAGE,
            page=story_private,
            sort_order=10,
        )

        resp_menu_anon = client.get('/')
        anon_nav_html = resp_menu_anon.content.decode('utf-8')
        self.assertIn('Stories', anon_nav_html)
        self.assertIn('1852 Voyage', anon_nav_html)
        self.assertNotIn('Draft Research Notes', anon_nav_html)
        self.assertNotIn('Internal', anon_nav_html)

        # Site manager (owner of primary_tree) sees private items too
        client.force_login(self.tree.owner)
        resp_menu_owner = client.get('/')
        owner_nav_html = resp_menu_owner.content.decode('utf-8')
        self.assertIn('Draft Research Notes', owner_nav_html)
        self.assertIn('Internal', owner_nav_html)
        self.assertEqual(client.get(story_private.get_absolute_url()).status_code, 200)

    def test_import_site_plugin_hooks_and_page_image_media_deploy(self):
        from trees.importers.media import get_referenced_media_paths, verify_media_integrity

        selma = self.find_person('Selma', 'Klein')
        selma.atid = 'I401'
        selma.save()

        with tempfile.TemporaryDirectory() as tmp_dir, tempfile.TemporaryDirectory() as media_dir:
            data_dir = Path(tmp_dir)
            (data_dir / 'pages').mkdir()
            (data_dir / 'pages' / 'images').mkdir()
            (data_dir / 'pages' / 'home.html').write_text(
                '<p>Welcome [[person:I401]]</p>[[figure:crest]]',
                encoding='utf-8',
            )
            (data_dir / 'pages' / 'images' / 'crest.jpg').write_bytes(b'fake-crest-jpg-data')

            plugin_code = f"""
from pathlib import Path
from trees.importers.base import (
    ImportPlugin,
    MenuItemSpec,
    PageImageSpec,
    PageSpec,
    SiteConfigSpec,
)

DATA_DIR = Path(__file__).resolve().parent

class ShowcaseSitePlugin(ImportPlugin):
    def get_site_config(self, context):
        return SiteConfigSpec(
            title='Synthetic Showcase',
            subtitle='Imported via Plugin',
            copyright='© 2026 Synthetic',
            primary_tree_name={self.tree.name!r},
            home_page_slug='home',
            require_login=False,
        )

    def get_pages(self, context):
        return [
            PageSpec(
                slug='home',
                title='Synthetic Home',
                html_path=DATA_DIR / 'pages' / 'home.html',
                related_person_atids=('@I401@',),
            ),
            PageSpec(
                slug='about',
                title='About This Tree',
                short_title='About',
                body_html='<p>About page</p>',
                show_in_footer=True,
                sort_order=20,
            ),
        ]

    def get_page_images(self, context):
        return [
            PageImageSpec(
                slug='crest',
                image_path=DATA_DIR / 'pages' / 'images' / 'crest.jpg',
                page_slug='home',
                alt_text='Family Crest',
                caption='Crest',
            ),
        ]

    def get_menu_items(self, context):
        return [
            MenuItemSpec(label='Home', target_type='home', sort_order=10),
            MenuItemSpec(label='Fan', target_type='fan', sort_order=20),
            MenuItemSpec(
                label='Stories',
                target_type='dropdown',
                sort_order=30,
                children=(
                    MenuItemSpec(label='About', target_type='page', page_slug='about', sort_order=10),
                ),
            ),
        ]
"""
            (data_dir / 'importer.py').write_text(plugin_code, encoding='utf-8')

            with override_settings(MEDIA_ROOT=media_dir, TREEHOSTER_DATA_DIR=str(data_dir), TREEHOSTER_IMPORTER=''):
                out1 = io.StringIO()
                call_command('import_site', stdout=out1)
                self.assertIn('2 page(s), 1 image(s), 4 menu item(s)', out1.getvalue())

                website = Website.get_active()
                self.assertEqual(website.title, 'Synthetic Showcase')
                self.assertEqual(website.primary_tree_id, self.tree.id)
                self.assertEqual(website.home_page.slug, 'home')
                self.assertIn(selma, list(website.home_page.related_people.all()))

                # PageImage is copied deterministically and tracked by deploy_media helpers
                self.assertTrue((Path(media_dir) / 'pages' / 'home' / 'crest.jpg').is_file())
                ref_paths = get_referenced_media_paths()
                self.assertIn('pages/home/crest.jpg', ref_paths)
                self.assertEqual(verify_media_integrity(Path(media_dir)), [])

                # Re-running import_site is strictly idempotent
                out2 = io.StringIO()
                call_command('import_site', stdout=out2)
                self.assertEqual(Page.objects.filter(website=website).count(), 2)
                self.assertEqual(PageImage.objects.filter(website=website).count(), 1)
                self.assertEqual(MenuItem.objects.filter(website=website).count(), 4)


class MultiDeploymentToolsTests(BaseTest):
    def test_init_list_and_render_deploy_configs(self):
        from trees.deployments import discover_deployments

        with tempfile.TemporaryDirectory() as tmp_dir:
            data_dir = Path(tmp_dir)

            # 1. Scaffold a public showcase deployment + a private deployment
            out_init1 = io.StringIO()
            call_command(
                'init_deployment',
                'northbranch',
                domain='northbranch.example.com',
                title='North Branch Roots',
                root_name='Jane Doe 1870',
                root_scope='upstream',
                prune_to_root=True,
                data_dir=str(data_dir),
                stdout=out_init1,
            )
            self.assertTrue((data_dir / 'deployments' / 'northbranch' / 'deployment.yaml').is_file())
            self.assertTrue((data_dir / 'deployments' / 'northbranch' / 'pages' / 'home' / 'body.html').is_file())
            self.assertTrue((data_dir / 'deployments' / 'northbranch' / 'pages' / 'about' / 'body.html').is_file())
            self.assertTrue((data_dir / 'deployments' / 'northbranch' / 'pages' / 'about' / 'preview.html').is_file())

            out_init2 = io.StringIO()
            call_command(
                'init_deployment',
                'privatevault',
                domain='vault.example.com',
                title='Private Vault',
                private=True,
                no_pages=True,
                data_dir=str(data_dir),
                stdout=out_init2,
            )
            self.assertTrue((data_dir / 'deployments' / 'privatevault' / 'deployment.yaml').is_file())
            self.assertFalse((data_dir / 'deployments' / 'privatevault' / 'pages').exists())

            # 2. Discover & list deployments
            with override_settings(TREEHOSTER_DATA_DIR=str(data_dir), TREEHOSTER_IMPORTER=''):
                found = discover_deployments(data_dir=data_dir)
                self.assertEqual(set(found.keys()), {'northbranch', 'privatevault'})
                self.assertFalse(found['northbranch'].require_login)
                self.assertTrue(found['northbranch'].import_jobs[0].prune_to_root)
                self.assertEqual(found['northbranch'].import_jobs[0].root_scope, 'upstream')
                self.assertTrue(found['privatevault'].require_login)
                self.assertEqual(found['privatevault'].pages, [])

                out_list = io.StringIO()
                call_command('list_deployments', data_dir=str(data_dir), stdout=out_list)
                list_text = out_list.getvalue()
                self.assertIn('[northbranch] North Branch Roots', list_text)
                self.assertIn('PUBLIC (no login)', list_text)
                self.assertIn('[privatevault] Private Vault', list_text)
                self.assertIn('PRIVATE (login required)', list_text)

                # 3. Render Nginx, Gunicorn socket/service, and .env.production
                out_rc1 = io.StringIO()
                call_command('render_deploy_configs', render_all=True, data_dir=str(data_dir), stdout=out_rc1)
                gen_nb = data_dir / 'deployments' / 'northbranch' / 'generated'
                gen_pv = data_dir / 'deployments' / 'privatevault' / 'generated'

                nginx_text = (gen_nb / 'northbranch.example.com.conf').read_text(encoding='utf-8')
                self.assertIn('server_name northbranch.example.com', nginx_text)
                self.assertIn('alias /var/www/northbranch.example.com/media/;', nginx_text)
                self.assertIn('gunicorn-northbranch.sock', nginx_text)

                svc_text = (gen_nb / 'gunicorn-northbranch.service').read_text(encoding='utf-8')
                self.assertIn('WorkingDirectory=/var/www/northbranch.example.com/treehoster', svc_text)

                env_nb = (gen_nb / '.env.production').read_text(encoding='utf-8')
                self.assertIn('REQUIRE_LOGIN=0', env_nb)
                self.assertIn('TREEHOSTER_DEPLOYMENT="northbranch"', env_nb)

                env_pv = (gen_pv / '.env.production').read_text(encoding='utf-8')
                self.assertIn('REQUIRE_LOGIN=1', env_pv)

                # Re-running without --force preserves existing .env.production secret key
                out_rc2 = io.StringIO()
                call_command('render_deploy_configs', 'northbranch', data_dir=str(data_dir), stdout=out_rc2)
                self.assertIn('preserved existing', out_rc2.getvalue())
                self.assertEqual((gen_nb / '.env.production').read_text(encoding='utf-8'), env_nb)

    def test_push_deployment_remote_openrsync_and_dry_run(self):
        import sqlite3
        from unittest.mock import MagicMock, patch
        from trees.deployments import (
            DeploymentSpec,
            ServerDeployTarget,
            get_sqlite_referenced_media_paths,
            push_deployment_remote,
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            db_path = root / 'trees.sqlite3'
            media_dir = root / 'media'
            (media_dir / 'citations').mkdir(parents=True)
            (media_dir / 'pages').mkdir(parents=True)
            (media_dir / 'citations' / 'entry1.jpg').write_bytes(b'cite-img')
            (media_dir / 'pages' / 'hero.jpg').write_bytes(b'hero-img')

            conn = sqlite3.connect(str(db_path))
            conn.execute('CREATE TABLE trees_citation_image (image TEXT)')
            conn.execute('CREATE TABLE trees_page_image (image TEXT)')
            conn.execute("INSERT INTO trees_citation_image VALUES ('citations/entry1.jpg')")
            conn.execute("INSERT INTO trees_page_image VALUES ('pages/hero.jpg')")
            conn.commit()
            conn.close()

            self.assertEqual(
                get_sqlite_referenced_media_paths(db_path),
                ['citations/entry1.jpg', 'pages/hero.jpg'],
            )

            spec = DeploymentSpec(
                slug='branchtest',
                domain='branch.example.com',
                title='Branch Test',
                server=ServerDeployTarget(
                    host='192.0.2.55',
                    user='deploy',
                    project_dir='/var/www/branch.example.com',
                    remote_group='webgrp',
                    gunicorn_service='gunicorn-bt',
                    ssh_port=2222,
                ),
            )

            mock_res = MagicMock(returncode=0, stdout='', stderr='')
            with patch('subprocess.run', return_value=mock_res) as mock_run:
                summary = push_deployment_remote(
                    spec,
                    db_path=db_path,
                    media_root=media_dir,
                    dry_run=False,
                    stdout=io.StringIO(),
                )

            self.assertTrue(summary['db_pushed'])
            self.assertEqual(summary['media_deployed'], 2)
            self.assertTrue(summary['restarted'])
            self.assertEqual(summary['missing_media'], [])

            # 1) DB rsync, 2) DB swap ssh, 3) media rsync, 4) media chgrp ssh, 5) post-deploy ssh
            self.assertEqual(mock_run.call_count, 5)
            db_rsync_argv = mock_run.call_args_list[0].args[0]
            self.assertEqual(db_rsync_argv[0], 'rsync')
            self.assertIn('deploy@192.0.2.55:/var/www/branch.example.com/treehoster/treesnew.sqlite3', db_rsync_argv)

            swap_argv = mock_run.call_args_list[1].args[0]
            self.assertIn('trees.sqlite3.bak', swap_argv[-1])
            self.assertIn('chgrp webgrp', swap_argv[-1])
            self.assertIn('chmod 660', swap_argv[-1])
            self.assertNotIn('sudo chgrp', swap_argv[-1])

            media_rsync_argv = mock_run.call_args_list[2].args[0]
            self.assertEqual(media_rsync_argv[0], 'rsync')
            self.assertIn('deploy@192.0.2.55:/var/www/branch.example.com/media/', media_rsync_argv)

            post_argv = mock_run.call_args_list[4].args[0]
            self.assertIn('-t', post_argv)
            self.assertIn('collectstatic --noinput', post_argv[-1])
            self.assertIn('clear_cache', post_argv[-1])
            self.assertIn('sudo systemctl restart gunicorn-bt', post_argv[-1])

            # Dry-run should only run the 2 rsync --dry-run commands (no swap, chgrp, or restart SSH)
            with patch('subprocess.run', return_value=mock_res) as mock_dry_run:
                dry_summary = push_deployment_remote(
                    spec,
                    db_path=db_path,
                    media_root=media_dir,
                    dry_run=True,
                    stdout=io.StringIO(),
                )
            self.assertTrue(dry_summary['dry_run'])
            self.assertEqual(mock_dry_run.call_count, 2)
            self.assertIn('--dry-run', mock_dry_run.call_args_list[0].args[0])
            self.assertIn('--dry-run', mock_dry_run.call_args_list[1].args[0])

    def test_deployment_site_sync_and_active_deployment_import_site(self):
        from django.contrib.sites.models import Site
        from trees.deployments import DeploymentSpec, sync_django_sites_for_deployment
        from trees.importers.base import MenuItemSpec, PageSpec
        from trees.importers.site_content import run_site_import

        spec = DeploymentSpec(
            slug='sampledep',
            domain='sampledep.example.com',
            title='Sample Showcase',
            subtitle='Testing active deployment',
            require_login=False,
            home_page_slug='home',
            pages=[
                PageSpec(
                    slug='home',
                    title='Welcome Sample',
                    body_html='<p>Hello [[tree|Tree]]</p>',
                ),
            ],
            menu_items=[
                MenuItemSpec(label='Home', target_type='home', sort_order=10),
                MenuItemSpec(label='Tree', target_type='tree', sort_order=20),
            ],
        )

        sync_django_sites_for_deployment(spec)
        self.assertEqual(Site.objects.get(id=1).domain, 'sampledep.example.com')
        self.assertEqual(Site.objects.get(id=1).name, 'Sample Showcase')

        summary = run_site_import(plugins=[], deployment=spec, stdout=io.StringIO())
        self.assertEqual(summary['pages_upserted'], 1)
        self.assertEqual(summary['menu_items_synced'], 2)
        website = Website.get_active()
        self.assertEqual(website.code, 'sampledep')
        self.assertEqual(website.title, 'Sample Showcase')
        self.assertEqual(website.home_page.slug, 'home')
        self.assertEqual(website.primary_tree_id, self.tree.id)


class PageBundlesAndShortcodesTests(BaseTest):
    def test_folder_per_page_bundle_import_images_pdfs_previews_and_pruning(self):
        import datetime
        from django.template import Context, Template
        from trees.deployments import DeploymentSpec
        from trees.importers.base import PageSpec
        from trees.importers.media import get_referenced_media_paths, verify_media_integrity
        from trees.importers.site_content import run_site_import

        self.tree.visibility = Visibility.PUBLIC
        self.tree.save(update_fields=['visibility'])

        pub_person = Person.objects.create(
            tree=self.tree,
            given_name='Anna Maria',
            family_name='Weber',
            year_range='1857-1931',
            gender_code='female',
            visibility=Visibility.PUBLIC,
            atid='@I901@',
        )
        priv_person = Person.objects.create(
            tree=self.tree,
            given_name='Living',
            family_name='Weber',
            year_range='1990-',
            gender_code='male',
            visibility=Visibility.PRIVATE,
            atid='@I902@',
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            pages_dir = root / 'pages'
            media_dir = root / 'media'

            # Home bundle
            home_dir = pages_dir / 'home'
            (home_dir / 'images').mkdir(parents=True)
            (home_dir / 'body.html').write_text(
                '<p>Welcome!</p>[[page_preview:story_one]]',
                encoding='utf-8',
            )

            # Story bundle with duplicate stems (.jpg & .png), PDF, dotfiles, preview, anchors, .rot
            story_dir = pages_dir / 'story_one'
            (story_dir / 'images').mkdir(parents=True)
            (story_dir / 'images' / '.DS_Store').write_bytes(b'ignore-me')
            (story_dir / 'images' / '.gitkeep').write_bytes(b'')
            (story_dir / 'images' / 'map.jpg').write_bytes(b'jpg-bytes')
            (story_dir / 'images' / 'map.png').write_bytes(b'png-bytes')
            (story_dir / 'images' / 'doc.pdf').write_bytes(b'%PDF-1.4 fake')
            (story_dir / 'preview.html').write_text(
                '<p>Story about <a href="[[person_url:Anna Maria Weber 1857]]">Anna</a>.</p>',
                encoding='utf-8',
            )
            (story_dir / 'body.html').write_text(
                '<p><a href="[[person_url:Anna Maria Weber 1857]]"><b>Anna</b></a> and '
                '<a href="[[person_url:Living Weber 1990]]">Hidden</a></p>'
                '<p><a href="[[image:map.png]]"><img src="[[image:map.jpg]]"/></a></p>'
                '<p><a href="[[file:doc.pdf]]">Download PDF</a></p>'
                '<p><a href="[[page_url:unlisted_note]]#sec1">Read note</a></p>'
                '<p><i class="rot">ref.</i></p>',
                encoding='utf-8',
            )

            # Unlisted sub-page bundle
            note_dir = pages_dir / 'unlisted_note'
            note_dir.mkdir(parents=True)
            (note_dir / 'body.html').write_text(
                '<a name="sec1"></a><p>Cross-page image: <img src="[[image:story_one/map.jpg]]"/></p>',
                encoding='utf-8',
            )

            spec = DeploymentSpec(
                slug='bundletest',
                domain='bundletest.example.com',
                title='Bundle Showcase',
                require_login=False,
                home_page_slug='home',
                primary_tree_name=self.tree.name,
                pages=[
                    PageSpec(slug='home', title='Home', page_dir=home_dir, sort_order=1),
                    PageSpec(
                        slug='story_one',
                        title='Story One',
                        page_dir=story_dir,
                        pub_date='2019-01-06',
                        sort_order=10,
                    ),
                    PageSpec(
                        slug='unlisted_note',
                        title='Unlisted Note',
                        page_dir=note_dir,
                        visibility=Visibility.UNLISTED,
                        sort_order=20,
                    ),
                ],
            )

            with override_settings(MEDIA_ROOT=str(media_dir)):
                summary = run_site_import(plugins=[], deployment=spec, stdout=io.StringIO())
                self.assertEqual(summary['pages_upserted'], 3)
                self.assertEqual(summary['images_upserted'], 3)  # map.jpg, map.png, doc.pdf (dotfiles skipped)

                story = Page.objects.get(slug='story_one')
                self.assertEqual(story.pub_date, datetime.date(2019, 1, 6))
                self.assertFalse(story.show_gallery)
                self.assertIn('[[person_url:Anna Maria Weber 1857]]', story.preview_html)

                # Both same-stem files exist without collision and pass integrity check
                self.assertTrue((media_dir / 'pages' / 'story_one' / 'map.jpg').is_file())
                self.assertTrue((media_dir / 'pages' / 'story_one' / 'map.png').is_file())
                self.assertTrue((media_dir / 'pages' / 'story_one' / 'doc.pdf').is_file())
                refs = get_referenced_media_paths()
                self.assertIn('pages/story_one/map.jpg', refs)
                self.assertIn('pages/story_one/map.png', refs)
                self.assertIn('pages/story_one/doc.pdf', refs)
                self.assertEqual(verify_media_integrity(media_dir), [])

                # Check anonymous rendering of Home, /pages/, /p/story_one/, and /p/unlisted_note/
                self.client.logout()
                r_home = self.client.get(reverse('trees:home'))
                self.assertEqual(r_home.status_code, 200)
                self.assertContains(r_home, 'Story One')
                self.assertContains(r_home, pub_person.get_absolute_url())

                r_idx = self.client.get(reverse('trees:page.index'))
                self.assertEqual(r_idx.status_code, 200)
                self.assertContains(r_idx, 'Story One')
                self.assertContains(r_idx, pub_person.get_absolute_url())
                # Unlisted page is hidden from public /pages/ index
                self.assertNotContains(r_idx, 'Unlisted Note')

                r_story = self.client.get(reverse('trees:page.detail', args=['story_one']))
                self.assertEqual(r_story.status_code, 200)
                self.assertContains(r_story, pub_person.get_absolute_url())
                self.assertNotContains(r_story, priv_person.get_absolute_url())
                self.assertContains(r_story, 'pages/story_one/map.png')
                self.assertContains(r_story, 'pages/story_one/map.jpg')
                self.assertContains(r_story, 'pages/story_one/doc.pdf')
                self.assertContains(r_story, '/p/unlisted_note/#sec1')
                self.assertContains(r_story, '<i class="rot">ref.</i>')
                # show_gallery=False suppresses duplicate bottom Gallery section
                self.assertNotContains(r_story, '<h4>Gallery</h4>')

                # Unlisted page is directly reachable by URL and resolves cross-page image & anchor
                r_note = self.client.get(reverse('trees:page.detail', args=['unlisted_note']))
                self.assertEqual(r_note.status_code, 200)
                self.assertContains(r_note, 'name="sec1"')
                self.assertContains(r_note, 'pages/story_one/map.jpg')

                # Test {% person_url %} template tag in trees_extras (public vs private)
                tpl = Template(
                    "{% load trees_extras %}"
                    "{% person_url 'Anna Maria' 'Weber' '1857' %}|"
                    "{% person_url 'Living' 'Weber' '1990' %}"
                )
                rendered_tag = tpl.render(Context({'tree': self.tree}))
                self.assertEqual(rendered_tag, f'{pub_person.get_absolute_url()}|#')

                # Removing a source file from images/ prunes its stale PageImage on re-import
                (story_dir / 'images' / 'doc.pdf').unlink()
                run_site_import(plugins=[], deployment=spec, stdout=io.StringIO())
                self.assertEqual(PageImage.objects.filter(page=story).count(), 2)

                # Verify [[citation_image:...]], [[tafel]], <video>, and img srcset
                from trees.content import render_page_html
                src_obj = Source.objects.create(tree=self.tree, source_type_code='church_register', name='Parish Book')
                cite_obj = Citation.objects.create(tree=self.tree, source=src_obj, label='Entry 1')
                CitationImage.objects.create(
                    citation=cite_obj,
                    image='citations/scan1.jpg',
                    original_filename='scan1.jpg',
                )
                self.tree.root_person = pub_person
                self.tree.save(update_fields=['root_person'])
                FamilyMembership.objects.create(
                    person=pub_person,
                    role_code='child',
                    relationship_type_code='biological',
                )
                extra_html = render_page_html(
                    '<a href="[[citation_image:scan1.jpg]]">Scan</a>'
                    '<img src="[[image:story_one/map.jpg]]" srcset="[[image:story_one/map.png]] 2x"/>'
                    '<video controls><source src="[[image:story_one/map.jpg]]" type="video/mp4"/></video>'
                    '[[tafel]]',
                    website=Website.get_active(),
                    tree=self.tree,
                )
                self.assertIn('citations/scan1.jpg', extra_html)
                self.assertIn('srcset=', extra_html)
                self.assertIn('<video', extra_html)
                self.assertIn('tafel-embed', extra_html)
                self.assertIn('th-tafel-embed-card', extra_html)
                self.assertIn('th-tafel-embed-gen-row', extra_html)
                self.assertIn('th-tafel-embed-surname', extra_html)
                self.assertIn(pub_person.get_tafel_url(), extra_html)
                self.assertIn(pub_person.get_fan_url(), extra_html)
                self.assertNotIn('style="', extra_html)
                self.assertIn(pub_person.get_absolute_url(), extra_html)


class VisualRedesignAndThemeTests(BaseTest):
    def test_no_bootstrap_or_openlayers_and_theme_switcher_present(self):
        from django.conf import settings as django_settings
        from django.test import Client
        from trees.deployments import DeploymentSpec, render_server_env

        # CSP keeps scripts & styles strictly 'self' (images allow 'self', data:, and configured map tile hosts)
        self.assertEqual(django_settings.CSP_STYLE_SRC, ("'self'",))
        self.assertEqual(django_settings.CSP_SCRIPT_SRC, ("'self'",))
        self.assertIn("'self'", django_settings.CSP_IMG_SRC)
        self.assertIn("data:", django_settings.CSP_IMG_SRC)
        self.assertFalse(hasattr(django_settings, 'BOOTSTRAP'))

        # Generated production .env omits BOOTSTRAP
        spec = DeploymentSpec(slug='sample', domain='sample.example.com', title='Sample')
        self.assertNotIn('BOOTSTRAP=', render_server_env(spec))

        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()
        selma = self.find_person('Selma', 'Klein')

        client = Client()
        for url in (
            reverse('trees:home'),
            reverse('login'),
            self.tree.get_absolute_url(),
            self.tree.get_fan_url(),
            selma.get_absolute_url(),
        ):
            resp = client.get(url)
            self.assertEqual(resp.status_code, 200, f'Expected 200 for {url}')
            html = resp.content.decode('utf-8')
            lower = html.lower()
            self.assertNotIn('bootstrap', lower, f'Unexpected bootstrap reference in {url}')
            self.assertNotIn('cdn.jsdelivr.net', lower, f'Unexpected CDN reference in {url}')
            self.assertNotIn('openlayers', lower, f'Unexpected openlayers reference in {url}')
            self.assertNotIn('user-scalable=no', lower, f'Zoom should not be disabled in {url}')
            self.assertNotIn('maximum-scale=1.0', lower, f'Max scale should not be locked in {url}')
            self.assertIn('data-theme-choice="light"', html)
            self.assertIn('data-theme-choice="sepia"', html)
            self.assertIn('data-theme-choice="dark"', html)
            self.assertIn('id="themePickerBtn"', html)

        # Person detail does not duplicate the tree link / search bar above vitals,
        # while the main navbar carries the inline search field instead of a Search nav link.
        person_html = client.get(selma.get_absolute_url()).content.decode('utf-8')
        self.assertNotIn('class="tree-subbar"', person_html)
        self.assertIn('id="nav-tree-search"', person_html)
        nav_html = person_html.split('<nav', 1)[1].split('</nav>', 1)[0]
        self.assertNotIn('>Home<', nav_html)
        self.assertNotIn('>Tree<', nav_html)
        self.assertNotIn('>Search<', nav_html)
        self.assertIn('href="/contact/"', nav_html)
        self.assertIn('Contact', nav_html)

        # Contact page renders configurable name, bio, and email, and appears in main menu & footer
        website = Website.get_active()
        website.contact_name = 'Jane Researcher'
        website.contact_bio = 'Compiling historical parish records.\n\nHappy to share sources.'
        website.contact_email = 'jane@example.com'
        website.save()

        contact_resp = client.get(reverse('trees:contact'))
        self.assertEqual(contact_resp.status_code, 200)
        contact_html = contact_resp.content.decode('utf-8')
        self.assertIn('Jane Researcher', contact_html)
        self.assertIn('Compiling historical parish records.', contact_html)
        self.assertIn('mailto:jane@example.com', contact_html)
        contact_footer = contact_html.split('<footer', 1)[1].split('</footer>', 1)[0]
        self.assertIn('>Contact<', contact_footer)


class VisualizationTests(BaseTest):
    def _extract_json_script(self, response, script_id):
        html = response.content.decode('utf-8')
        pattern = r'<script id="' + re.escape(script_id) + r'" type="application/json">(.*?)</script>'
        match = re.search(pattern, html, re.DOTALL)
        self.assertIsNotNone(match, f'JSON script "{script_id}" not found in response')
        return json.loads(match.group(1))

    def test_all_four_visualization_routes_payloads_and_menu_dropdown(self):
        from django.test import Client

        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()
        website = Website.get_active()
        website.primary_tree = self.tree
        website.save()
        MenuItem.objects.filter(website=website).delete()

        selma = self.find_person('Selma', 'Klein')
        client = Client()

        # Default main menu groups Fan Chart + 4 new charts under "Visualizations" dropdown
        home_html = client.get(reverse('trees:home')).content.decode('utf-8')
        nav_html = home_html.split('<nav', 1)[1].split('</nav>', 1)[0]
        self.assertIn('Visualizations', nav_html)
        self.assertIn(self.tree.get_fan_url(), nav_html)
        self.assertIn(self.tree.get_hourglass_url(), nav_html)
        self.assertIn(self.tree.get_descendants_url(), nav_html)
        self.assertIn(self.tree.get_timeline_url(), nav_html)
        self.assertIn(self.tree.get_completeness_url(), nav_html)

        # Footer retains Fan Chart even when Fan Chart lives inside the Visualizations dropdown
        footer_html = home_html.split('<footer', 1)[1].split('</footer>', 1)[0]
        self.assertIn(self.tree.get_fan_url(), footer_html)

        # All 8 routes (tree + person) return 200 with valid JSON payloads and zero inline style= attrs
        checks = [
            (self.tree.get_hourglass_url(), 'hourglass-chart-data'),
            (selma.get_hourglass_url(), 'hourglass-chart-data'),
            (self.tree.get_descendants_url(), 'descendants-chart-data'),
            (selma.get_descendants_url(), 'descendants-chart-data'),
            (self.tree.get_timeline_url(), 'timeline-chart-data'),
            (selma.get_timeline_url(), 'timeline-chart-data'),
            (self.tree.get_completeness_url(), 'completeness-chart-data'),
            (selma.get_completeness_url(), 'completeness-chart-data'),
        ]
        for url, script_id in checks:
            resp = client.get(url)
            self.assertEqual(resp.status_code, 200, f'Expected 200 for {url}')
            payload = self._extract_json_script(resp, script_id)
            self.assertEqual(payload['tree']['id'], self.tree.id)
            self.assertNotIn('style="', resp.content.decode('utf-8'), f'Unexpected inline style attr in {url}')

        # Person detail links to all 4 new visualizations
        p_html = client.get(selma.get_absolute_url()).content.decode('utf-8')
        self.assertIn(selma.get_hourglass_url(), p_html)
        self.assertIn(selma.get_descendants_url(), p_html)
        self.assertIn(selma.get_timeline_url(), p_html)
        self.assertIn(selma.get_completeness_url(), p_html)

    def test_private_tree_access_and_private_person_redaction(self):
        from django.test import Client

        self.tree.visibility = Visibility.PRIVATE
        self.tree.save()

        anon = Client()
        for url in (
            self.tree.get_hourglass_url(),
            self.tree.get_descendants_url(),
            self.tree.get_timeline_url(),
            self.tree.get_completeness_url(),
        ):
            resp = anon.get(url)
            self.assertIn(resp.status_code, (302, 403, 404))

        # Make tree public, mark a known ancestor private, verify redaction for anon vs owner
        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()
        karl = self.find_person('Karl', 'Miller')
        karl.visibility = Visibility.PRIVATE
        karl.save()
        try:
            root_p = self.tree.root_person or self.tree.me_person
            resp = anon.get(root_p.get_hourglass_url())
            self.assertEqual(resp.status_code, 200)
            hg_data = self._extract_json_script(resp, 'hourglass-chart-data')
            self.assertNotIn('Karl', json.dumps(hg_data))

            resp_tl = anon.get(self.tree.get_timeline_url())
            tl_data = self._extract_json_script(resp_tl, 'timeline-chart-data')
            self.assertFalse(any(p['id'] == karl.id for p in tl_data['people']))
        finally:
            karl.visibility = Visibility.PUBLIC
            karl.save()

    def test_descendants_auto_progenitor_and_pedigree_collapse_math(self):
        from trees.models import Family, FamilyMembership, RelationshipType, Role, Status
        from trees.visualizations import build_completeness_data, pick_default_descendant_root

        # Build a clean synthetic pedigree-collapse tree where child's parents are first cousins
        # sharing common grandparents (so grandparents appear 2x in Gen 3 -> implex > 0).
        t = Tree.objects.create(owner=self.owner, name='Collapse Test Tree', visibility=Visibility.PUBLIC)
        m = Gender.cached('male')
        f = Gender.cached('female')
        dec = Status.cached('deceased')
        bio = RelationshipType.cached('biological')
        r_f = Role.cached('father')
        r_m = Role.cached('mother')
        r_c = Role.cached('child')

        def mk(giv, fam, gen, yrs):
            return Person.objects.create(tree=t, given_name=giv, family_name=fam, gender=gen, status=dec, year_range=yrs)

        def link(father, mother, children):
            family = Family.objects.create(tree=t)
            if father:
                FamilyMembership.objects.create(family=family, person=father, role=r_f, relationship_type=bio)
            if mother:
                FamilyMembership.objects.create(family=family, person=mother, role=r_m, relationship_type=bio)
            for ch in children:
                FamilyMembership.objects.create(family=family, person=ch, role=r_c, relationship_type=bio)
            return family

        ggf = mk('Adam', 'Shared', m, '1750-1820')
        ggm = mk('Eva', 'Shared', f, '1755-1825')
        gf1 = mk('Hans', 'Shared', m, '1780-1850')
        gm1 = mk('Anna', 'Other', f, '1782-1852')
        gf2 = mk('Peter', 'Shared', m, '1784-1854')
        gm2 = mk('Maria', 'Else', f, '1786-1856')
        dad = mk('Karl', 'Shared', m, '1810-1880')
        mom = mk('Clara', 'Shared', f, '1812-1882')
        root = mk('Youngest', 'Shared', m, '1840-1910')

        link(ggf, ggm, [gf1, gf2])
        link(gf1, gm1, [dad])
        link(gf2, gm2, [mom])
        link(dad, mom, [root])
        # Root person also has a child-role self membership (matching GEDCOM import convention)
        t.root_person = root
        t.save()

        # Since `root` has 0 descendants, pick_default_descendant_root must auto-pick a progenitor with descendants
        progenitor = pick_default_descendant_root(t, can_view_private=True)
        self.assertIsNotNone(progenitor)
        self.assertIn(progenitor.id, (ggf.id, ggm.id))

        # Completeness & pedigree collapse math
        comp = build_completeness_data(t, root, can_view_private=True)
        self.assertEqual(comp['summary']['max_generation'], 3)
        self.assertEqual(comp['summary']['total_known_slots'], 10)  # 2 (Gen1) + 4 (Gen2) + 4 (Gen3: ggf,ggm x2)
        self.assertEqual(comp['summary']['total_unique_ancestors'], 8)
        self.assertEqual(comp['summary']['total_collapsed_slots'], 2)
        self.assertEqual(comp['summary']['implex_pct'], 20.0)
        self.assertEqual(comp['summary']['complete_through_gen'], 2)
        self.assertEqual(comp['summary']['repeated_ancestors_count'], 2)
        collapsed_ids = {cp['id'] for cp in comp['collapse_people']}
        self.assertEqual(collapsed_ids, {ggf.id, ggm.id})
        self.assertGreaterEqual(comp['summary']['brick_walls_count'], 4)

    def test_group_b_visualizations_evidence_tiers_and_village_network(self):
        from django.test import Client
        from trees.models import Citation, CitationRole, Language, PersonCitation, Source, SourceType, Transcription, TranscriptionType
        from trees.visualizations import _build_locality_normalizer, compute_person_evidence_map

        # 1. Locality normalizer strips wards, skips generic country/state, merges minor spelling drift
        resolve, _ = _build_locality_normalizer([
            'Steinseltz, Elsaß, Deutschland',
            'Steinseltz, Elsaß, Deutschland',
            'Steinselz, Elsaß, Deutschland',
            'Akron Ward 2, Summit, Ohio, USA',
            'Akron, Summit, Ohio, USA',
            'Germany',
            'USA',
        ])
        self.assertEqual(resolve('Steinselz, Elsaß, Deutschland'), 'Steinseltz')
        self.assertEqual(resolve('Akron Ward 2, Summit, Ohio, USA'), 'Akron')
        self.assertIsNone(resolve('Germany'))
        self.assertIsNone(resolve('USA'))

        # 2. Evidence tier calculation (0=Uncited, 1=Cited only, 2=Transcribed, 3=Transcribed+Translated)
        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()
        website = Website.get_active()
        website.primary_tree = self.tree
        website.save()
        MenuItem.objects.filter(website=website).delete()

        selma = self.find_person('Selma', 'Klein')
        karl = self.find_person('Karl', 'Miller')
        friedrich = self.find_person('Friedrich', 'Miller', 1843)
        src = Source.objects.create(tree=self.tree, name='Test Register', source_type=SourceType.cached('church_register'))
        c1 = Citation.objects.create(tree=self.tree, source=src, label='Cite 1')
        c2 = Citation.objects.create(tree=self.tree, source=src, label='Cite 2')
        c3 = Citation.objects.create(tree=self.tree, source=src, label='Cite 3')
        subj = CitationRole.cached('subject')
        PersonCitation.objects.create(person=selma, citation=c1, citation_role=subj)
        PersonCitation.objects.create(person=karl, citation=c2, citation_role=subj)
        PersonCitation.objects.create(person=friedrich, citation=c3, citation_role=subj)
        Transcription.objects.create(
            citation=c2, language=Language.cached('de'),
            transcription_type=TranscriptionType.cached('original'), body_html='<p>DE</p>',
        )
        Transcription.objects.create(
            citation=c3, language=Language.cached('de'),
            transcription_type=TranscriptionType.cached('original'), body_html='<p>DE</p>',
        )
        Transcription.objects.create(
            citation=c3, language=Language.cached('en'),
            transcription_type=TranscriptionType.cached('translation'), body_html='<p>EN</p>',
        )

        ev_map = compute_person_evidence_map(self.tree, [selma.id, karl.id, friedrich.id])
        self.assertEqual(ev_map[selma.id]['tier'], 1)
        self.assertEqual(ev_map[karl.id]['tier'], 2)
        self.assertEqual(ev_map[friedrich.id]['tier'], 3)

        # 3. All 6 Group B routes return 200, embed valid JSON, have zero inline style=, and appear in Visualizations menu
        client = Client()
        home_html = client.get(reverse('trees:home')).content.decode('utf-8')
        nav_html = home_html.split('<nav', 1)[1].split('</nav>', 1)[0]
        self.assertIn(self.tree.get_origin_flow_url(), nav_html)
        self.assertIn(self.tree.get_evidence_url(), nav_html)
        self.assertIn(self.tree.get_migrations_url(), nav_html)

        for url, script_id in (
            (self.tree.get_origin_flow_url(), 'origin-flow-data'),
            (selma.get_origin_flow_url(), 'origin-flow-data'),
            (self.tree.get_evidence_url(), 'evidence-chart-data'),
            (selma.get_evidence_url(), 'evidence-chart-data'),
            (self.tree.get_migrations_url(), 'migrations-chart-data'),
            (selma.get_migrations_url(), 'migrations-chart-data'),
        ):
            resp = client.get(url)
            self.assertEqual(resp.status_code, 200, f'Expected 200 for {url}')
            payload = self._extract_json_script(resp, script_id)
            self.assertEqual(payload['tree']['id'], self.tree.id)
            self.assertNotIn('style="', resp.content.decode('utf-8'), f'Unexpected inline style attr in {url}')

        # 4. Evidence Heatmap recentering UI & Person Detail Evidence link
        p_detail_resp = client.get(karl.get_absolute_url())
        self.assertEqual(p_detail_resp.status_code, 200)
        self.assertContains(p_detail_resp, karl.get_evidence_url())

        ev_karl_resp = client.get(karl.get_evidence_url())
        self.assertEqual(ev_karl_resp.status_code, 200)
        ev_karl_html = ev_karl_resp.content.decode('utf-8')
        self.assertIn('id="ev-focus-search"', ev_karl_html)
        self.assertIn(friedrich.get_evidence_url(), ev_karl_html)
        ev_karl_payload = self._extract_json_script(ev_karl_resp, 'evidence-chart-data')
        self.assertEqual(ev_karl_payload['focus']['id'], karl.id)
        self.assertTrue(any(p['evidence_url'] == friedrich.get_evidence_url() for p in ev_karl_payload['people']))

        # 5. Fan chart JSON includes evidence_tier for "By Documentation" mode
        fan_resp = client.get(self.tree.get_fan_url())
        self.assertEqual(fan_resp.status_code, 200)
        fan_payload = self._extract_json_script(fan_resp, 'fan-chart-data')
        karl_node = next((n for n in fan_payload['nodes'] if n['id'] == karl.id), None)
        self.assertIsNotNone(karl_node)
        self.assertEqual(karl_node['evidence_tier'], 2)


class MappingAndGeocodingTests(BaseTest):
    def _extract_json_script(self, response, script_id):
        html = response.content.decode('utf-8')
        pattern = r'<script id="' + re.escape(script_id) + r'" type="application/json">(.*?)</script>'
        match = re.search(pattern, html, re.DOTALL)
        self.assertIsNotNone(match, f'JSON script "{script_id}" not found in response')
        return json.loads(match.group(1))

    def test_gedcom_coord_parsing_canonical_keys_and_haversine(self):
        from trees.models import Place
        from trees.geocoding import (
            canonical_place_key,
            find_nearby_places,
            haversine_km,
            parse_gedcom_coord,
            parse_place_components,
        )

        self.assertAlmostEqual(parse_gedcom_coord('N49.0104'), 49.0104, places=4)
        self.assertAlmostEqual(parse_gedcom_coord('S33.8688'), -33.8688, places=4)
        self.assertAlmostEqual(parse_gedcom_coord('E7.93213'), 7.93213, places=5)
        self.assertAlmostEqual(parse_gedcom_coord('W81.5190'), -81.5190, places=4)
        self.assertAlmostEqual(parse_gedcom_coord('-12.5'), -12.5, places=4)
        self.assertIsNone(parse_gedcom_coord(''))
        self.assertIsNone(parse_gedcom_coord('not-a-coord'))

        self.assertEqual(
            canonical_place_key('Steinseltz, Elsaß, Deutschland'),
            canonical_place_key('steinseltz, elsass, deutschland'),
        )
        self.assertEqual(
            canonical_place_key('Akron Ward 2, Summit, Ohio, USA'),
            canonical_place_key('Akron, Summit, Ohio, USA'),
        )

        locality, county, region, country = parse_place_components('Steinseltz, Bas-Rhin, Alsace, France')
        self.assertEqual(locality, 'Steinseltz')
        self.assertEqual(county, 'Bas-Rhin')
        self.assertEqual(region, 'Alsace')
        self.assertIn(country, ('France', 'Germany'))

        # Steinseltz to Rott (~2.8 km) and to Akron, OH (~6600 km)
        p1 = Place(id=1, tree=self.tree, name='Steinseltz, Alsace, France', canonical_key='p1', latitude=49.0104, longitude=7.9321)
        p2 = Place(id=2, tree=self.tree, name='Rott, Alsace, France', canonical_key='p2', latitude=49.0233, longitude=7.9089)
        p3 = Place(id=3, tree=self.tree, name='Akron, Ohio, USA', canonical_key='p3', latitude=41.0814, longitude=-81.5190)
        dist = haversine_km(p1.latitude, p1.longitude, p2.latitude, p2.longitude)
        self.assertTrue(1.5 < dist < 4.0)
        nearby = find_nearby_places(p1, [p1, p2, p3], radius_km=35.0)
        self.assertEqual(len(nearby), 1)
        self.assertEqual(nearby[0]['place'].id, 2)

    def test_sync_places_cache_priority_mocked_gov_nominatim_and_command(self):
        from unittest.mock import patch
        from django.core.management import call_command
        from trees.models import Place
        from trees.geocoding import geocode_place_record, sync_tree_places

        t = Tree.objects.create(owner=self.owner, name='Geo Sync Tree', visibility=Visibility.PUBLIC)
        p = Person.objects.create(tree=t, given_name='Hans', family_name='Bauer', gender_code='male')
        e1 = Event.objects.create(tree=t, person=p, event_type_code='birth', location='Steinseltz, Alsace, France')
        e2 = Event.objects.create(tree=t, person=p, event_type_code='death', location='Akron Ward 3, Summit, Ohio, USA')

        with tempfile.TemporaryDirectory() as tmp_dir:
            cache_path = Path(tmp_dir) / 'place_coords.json'
            cache_path.write_text(
                json.dumps({
                    'steinseltz, alsace, france': {
                        'lat': 49.0104,
                        'lng': 7.93213,
                        'precision': 'village',
                        'source': 'gov',
                        'gov_id': 'STELT1JN39XA',
                        'name': 'Steinseltz, Alsace, France',
                    },
                }),
                encoding='utf-8',
            )

            stats = sync_tree_places(
                t,
                cache_paths=[cache_path],
                gedcom_coords={'Akron Ward 3, Summit, Ohio, USA': (41.0814, -81.5190)},
            )
            self.assertEqual(stats['places_total'], 2)
            self.assertEqual(stats['places_geocoded'], 2)
            self.assertEqual(stats['events_linked'], 2)

            e1.refresh_from_db()
            e2.refresh_from_db()
            self.assertIsNotNone(e1.place_id)
            self.assertIsNotNone(e2.place_id)
            self.assertAlmostEqual(e1.place.latitude, 49.0104, places=4)
            self.assertEqual(e1.place.gov_id, 'STELT1JN39XA')
            self.assertEqual(e2.place.geocode_source, 'gedcom')

            # Offline CLI command runs cleanly without network
            out = io.StringIO()
            call_command('geocode_places', tree=str(t.id), cache=str(cache_path), offline=True, stdout=out)
            self.assertIn('2 geocoded', out.getvalue())

        # Mocked GOV + Nominatim live resolution
        unmapped = Place.objects.create(
            tree=t,
            name='Oberhofen, Alsace, France',
            canonical_key='oberhofen, alsace, france',
            locality='Oberhofen',
            region='Alsace',
            country='France',
        )
        fake_gov = [{
            'id': 'OBEFENJN39XA',
            'name': [{'value': 'Oberhofen'}],
            'position': {'lat': 49.016, 'lon': 7.947},
        }]
        with patch('trees.geocoding._http_get_json', return_value=fake_gov):
            entry = geocode_place_record(unmapped, provider='gov')
            self.assertIsNotNone(entry)
            self.assertEqual(entry['source'], 'gov')
            self.assertEqual(entry['gov_id'], 'OBEFENJN39XA')
            self.assertAlmostEqual(entry['lat'], 49.016, places=3)

        fake_nom = [{
            'lat': '41.0814',
            'lon': '-81.5190',
            'display_name': 'Canton, Stark County, Ohio, United States',
        }]
        us_place = Place.objects.create(
            tree=t,
            name='Canton, Stark, Ohio, USA',
            canonical_key='canton, stark, ohio, usa',
            locality='Canton',
            county='Stark',
            region='Ohio',
            country='USA',
        )
        with patch('trees.geocoding._http_get_json', return_value=fake_nom):
            entry2 = geocode_place_record(us_place, provider='nominatim', rate_limit_sec=0.0)
            self.assertIsNotNone(entry2)
            self.assertEqual(entry2['source'], 'nominatim')
            self.assertEqual(entry2['precision'], 'village')

    def test_map_places_lifepath_location_routes_privacy_and_editing(self):
        from django.test import Client
        from trees.geocoding import sync_tree_places
        from trees.models import MapBasemap

        self.tree.visibility = Visibility.PUBLIC
        self.tree.save()
        website = Website.get_active()
        website.primary_tree = self.tree
        website.save()
        MenuItem.objects.filter(website=website).delete()

        selma = self.find_person('Selma', 'Klein')

        # Create explicit geocoded events + a private-only place to test redaction
        ev_birth = Event.objects.create(
            tree=self.tree, person=selma, event_type_code='birth',
            date_text='1911', location='Steinseltz, Alsace, France',
        )
        Event.objects.create(
            tree=self.tree, person=selma, event_type_code='residence',
            date_text='1930', location='Rott, Alsace, France',
        )
        priv_person = Person.objects.create(
            tree=self.tree, given_name='Secret', family_name='Living',
            gender_code='male', visibility=Visibility.PRIVATE,
        )
        Event.objects.create(
            tree=self.tree, person=priv_person, event_type_code='birth',
            date_text='1999', location='Hiddenham, Nowhere, Germany',
        )

        sync_tree_places(
            self.tree,
            overrides={
                'steinseltz, alsace, france': {'lat': 49.0104, 'lng': 7.9321, 'precision': 'village'},
                'rott, alsace, france': {'lat': 49.0233, 'lng': 7.9089, 'precision': 'village'},
                'hiddenham, nowhere, germany': {'lat': 50.0, 'lng': 10.0, 'precision': 'village'},
            },
        )
        ev_birth.refresh_from_db()
        steinseltz_place = ev_birth.place
        self.assertIsNotNone(steinseltz_place)

        client = Client()

        # Nav dropdown has Ancestor Map and Footer has Places link
        home_html = client.get(reverse('trees:home')).content.decode('utf-8')
        nav_html = home_html.split('<nav', 1)[1].split('</nav>', 1)[0]
        footer_html = home_html.split('<footer', 1)[1].split('</footer>', 1)[0]
        self.assertIn(self.tree.get_map_url(), nav_html)
        self.assertIn(self.tree.get_places_url(), footer_html)

        # Tree & Person Map views return 200, redact private-only place, and contain zero inline style=
        website.default_basemap = MapBasemap.HISTORICAL_ATLAS
        website.save(update_fields=['default_basemap'])

        for map_url in (self.tree.get_map_url(), selma.get_map_url()):
            resp = client.get(map_url)
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode('utf-8')
            self.assertNotIn('style="', html)
            self.assertIn('vendor/leaflet/leaflet.js', html)
            self.assertIn('historical_overlays.js', html)
            self.assertIn('id="map-surname-btn"', html)
            self.assertIn('id="map-export-btn"', html)
            self.assertIn('id="map-focus-btn"', html)
            payload = self._extract_json_script(resp, 'map-chart-data')
            place_names = [p['name'] for p in payload['places']]
            self.assertIn('Steinseltz, Alsace, France', place_names)
            self.assertNotIn('Hiddenham, Nowhere, Germany', place_names)
            self.assertEqual(payload['tile_config']['default_basemap'], 'historical_atlas')
            self.assertIn('World_Shaded_Relief', payload['tile_config']['relief_url'])
            surname_names = [s['name'] for s in payload['surnames']]
            self.assertIn('Klein', surname_names)
            self.assertNotIn('Living', surname_names)
            self.assertTrue(any(p['map_url'] == selma.get_map_url() for p in payload['people']))
            self.assertFalse(any(p['name'] == 'Secret Living' for p in payload['people']))

        # MAP_OFFLINE_ONLY overrides default_basemap to 'offline' and clears external tile URLs
        with override_settings(MAP_OFFLINE_ONLY=True):
            off_resp = client.get(self.tree.get_map_url())
            off_payload = self._extract_json_script(off_resp, 'map-chart-data')
            self.assertEqual(off_payload['tile_config']['default_basemap'], 'offline')
            self.assertEqual(off_payload['tile_config']['relief_url'], '')

        # Person Detail renders collapsed Life-Path Map card ABOVE #events-col with route summary
        p_resp = client.get(selma.get_absolute_url())
        self.assertEqual(p_resp.status_code, 200)
        p_html = p_resp.content.decode('utf-8')
        self.assertContains(p_resp, 'person-lifepath-data')
        self.assertContains(p_resp, selma.get_map_url())
        self.assertIn('<details class="th-lifepath-card">', p_html)
        self.assertNotIn('<details class="th-lifepath-card" open', p_html)
        self.assertLess(p_html.index('th-lifepath-card'), p_html.index('id="events-col"'))
        lp = self._extract_json_script(p_resp, 'person-lifepath-data')
        self.assertGreaterEqual(len(lp['stops']), 2)
        self.assertIn('Steinseltz', lp['summary_route']['route_text'])
        self.assertIn('Rott', lp['summary_route']['route_text'])

        # Location Detail renders locator map + nearby places with BOTH km and mi
        loc_resp = client.get(steinseltz_place.get_absolute_url())
        self.assertEqual(loc_resp.status_code, 200)
        loc_html = loc_resp.content.decode('utf-8')
        self.assertNotIn('style="', loc_html)
        loc_data = self._extract_json_script(loc_resp, 'location-locator-data')
        self.assertEqual(loc_data['place']['id'], steinseltz_place.id)
        rott_nb = [nb for nb in loc_data['nearby'] if 'Rott' in nb['name']]
        self.assertEqual(len(rott_nb), 1)
        self.assertIn('distance_mi', rott_nb[0])
        self.assertGreater(rott_nb[0]['distance_mi'], 0.5)
        self.assertIn(f"{rott_nb[0]['distance_km']} km ({rott_nb[0]['distance_mi']} mi)", loc_html)

        # Places Index returns 200 and filters cleanly without leaking private-only place
        idx_resp = client.get(self.tree.get_places_url())
        self.assertEqual(idx_resp.status_code, 200)
        self.assertContains(idx_resp, 'Steinseltz')
        self.assertNotContains(idx_resp, 'Hiddenham')
        self.assertNotIn('style="', idx_resp.content.decode('utf-8'))

        # Place Edit requires edit permission; owner can update coordinates
        anon_edit = client.get(steinseltz_place.get_change_url())
        self.assertEqual(anon_edit.status_code, 302)

        self.client.force_login(self.owner)
        edit_get = self.client.get(steinseltz_place.get_change_url())
        self.assertEqual(edit_get.status_code, 200)
        self.assertNotIn('style="', edit_get.content.decode('utf-8'))
        edit_post = self.client.post(steinseltz_place.get_change_url(), {
            'name': steinseltz_place.name,
            'locality': 'Steinseltz',
            'county': 'Bas-Rhin',
            'region': 'Alsace',
            'country': 'France',
            'latitude': '49.011000',
            'longitude': '7.933000',
            'precision': 'village',
            'gov_id': 'STELT1JN39XA',
            'notes': 'Verified parish center',
            'submit': 'done',
        })
        self.assertEqual(edit_post.status_code, 302)
        steinseltz_place.refresh_from_db()
        self.assertAlmostEqual(steinseltz_place.latitude, 49.011, places=4)
        self.assertEqual(steinseltz_place.geocode_source, 'manual')


class FullTextSearchTests(BaseTest):
    """Tests for SearchDocument, SQLite FTS5, German/diacritic folding, snippets, privacy, and UI."""

    def setUp(self):
        super().setUp()
        self.search_tree = Tree.objects.create(
            owner=self.owner,
            name='Archival Research Tree',
            visibility=Visibility.PUBLIC,
        )
        Website.objects.all().delete()
        self.website = Website.objects.create(
            code='searchtest',
            title='Search Test Archive',
            primary_tree=self.search_tree,
            require_login=False,
        )

    def _add_person(self, tree, given_name, family_name, gender_code, year_range, *, birth_date=None, death_date=None, visibility=Visibility.PUBLIC):
        return Person.objects.create(
            tree=tree,
            gender_code=gender_code,
            given_name=given_name,
            family_name=family_name,
            year_range=year_range,
            birth_date=birth_date,
            death_date=death_date,
            visibility=visibility,
        )

    def test_full_text_search_all_categories_german_folding_syntax_and_snippets(self):
        from django.core.management import call_command
        from io import StringIO

        # 1. People (including umlaut & eszett)
        johann = self._add_person(
            self.search_tree, 'Johann Friedrich', 'Müller', 'male', '1840-1910',
            birth_date=datetime.date(1840, 5, 14),
            death_date=datetime.date(1910, 11, 2),
        )
        anna = self._add_person(
            self.search_tree, 'Anna', 'Großmann', 'female', '1844-1918',
            birth_date=datetime.date(1844, 3, 9),
        )

        # 2. Tag + TagGroup
        tag_group = TagGroup.objects.create(
            tree=self.search_tree,
            name='Origin of Surname',
            slug='surname-origin',
            prefix='sur',
        )
        tag = Tag.objects.create(
            tree=self.search_tree,
            group=tag_group,
            atid='T1',
            name='sur::Bavaria',
            label='Bavaria',
            slug='sur-bavaria',
        )
        TagMembership.objects.create(person=johann, tag=tag)

        # 3. Place & Events (including one event with NO location to guard against NoReverseMatch)
        place = Place.objects.create(
            tree=self.search_tree,
            name='Preußisch Eylau, East Prussia',
            canonical_key='preussisch eylau, east prussia',
            locality='Preußisch Eylau',
            region='East Prussia',
            country='Germany',
            latitude=54.38,
            longitude=20.63,
            notes='Historic parish seat near Königsberg.',
        )
        evt_birth = Event.objects.create(
            tree=self.search_tree,
            event_type=EventType.cached('birth'),
            person=johann,
            place=place,
            date=datetime.date(1840, 5, 14),
            date_text='14 May 1840',
            location='Preußisch Eylau, East Prussia',
            description='Born at the mill house on the northern road.',
        )
        evt_no_loc = Event.objects.create(
            tree=self.search_tree,
            event_type=EventType.cached('occupation'),
            person=johann,
            date=datetime.date(1868, 1, 1),
            date_text='1868',
            location=None,
            description='Master blacksmith and wheelwright <script>alert(1)</script>.',
        )

        # 4. Source & Citation with German + English HTML table transcriptions
        source = Source.objects.create(
            tree=self.search_tree,
            source_type=SourceType.cached('church_register'),
            name='Evangelische Kirche Preußisch Eylau Taufbuch',
            location='Preußisch Eylau',
            repository='Evangelisches Zentralarchiv Berlin',
            description='Lutheran parish baptismal ledger.',
        )
        citation = Citation.objects.create(
            tree=self.search_tree,
            source=source,
            label='1840 Baptism of Johann Friedrich Müller',
            locator='p. 42, Entry #17',
            date=datetime.date(1840, 5, 20),
            date_text='20 May 1840',
            notes='Ink faded on right margin; godfather was a shoemaker.',
        )
        Transcription.objects.create(
            citation=citation,
            language=Language.cached('de'),
            transcription_type=TranscriptionType.cached('original'),
            body_html='<table><tr><td>Johann Friedrich Müller</td><td>Sohn des Schmiedemeisters in Preußisch Eylau</td></tr></table>',
        )
        Transcription.objects.create(
            citation=citation,
            language=Language.cached('en'),
            transcription_type=TranscriptionType.cached('translation'),
            body_html='<p>Baptized on 20 May 1840. Son of the <strong>master blacksmith</strong> in Preußisch Eylau. Godparents: Karl Weber, master cooper.</p>',
        )
        EventCitation.objects.create(event=evt_birth, citation=citation, excerpt='Confirmed baptism date')
        PersonCitation.objects.create(person=johann, citation=citation, citation_role=CitationRole.cached('subject'))

        # 5. Public Story Page
        story = Page.objects.create(
            website=self.website,
            tree=self.search_tree,
            slug='blacksmith-chronicle',
            title='The Blacksmiths of Preußisch Eylau',
            summary='An archival essay on village craftsmen.',
            body_html='<p>Among the guild records of [[person:I1|Johann Müller]], the cooper and blacksmith trades stood side by side.</p>',
            pub_date=datetime.date(2025, 4, 10),
            visibility=Visibility.PUBLIC,
        )

        # Test rebuild_search_index command runs cleanly
        buf = StringIO()
        call_command('rebuild_search_index', stdout=buf)
        self.assertIn('Search index rebuilt:', buf.getvalue())

        client = Client()
        search_url = reverse('trees:tree.search', args=[self.search_tree.slug])

        # /search/?q=... redirects to primary_tree search preserving params
        root_search = client.get(reverse('trees:search'), {'q': 'Mueller', 'type': 'citation'})
        self.assertEqual(root_search.status_code, 302)
        self.assertIn(search_url, root_search['Location'])
        self.assertIn('q=Mueller', root_search['Location'])
        self.assertIn('type=citation', root_search['Location'])

        # German umlaut & digraph symmetry: "Mueller", "Muller", and "Müller" all find Johann & his citation!
        for variant in ('Mueller', 'Muller', 'Müller'):
            resp = client.get(search_url, {'q': variant})
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode('utf-8')
            self.assertIn(johann.get_absolute_url(), html, f'Missing person for query {variant}')
            self.assertIn(citation.get_absolute_url(), html, f'Missing citation for query {variant}')
            self.assertIn('th-search-mark', html)

        # Eszett symmetry: "Preussisch Eylau" matches "Preußisch Eylau" across Place, Source, Event, Citation, Story
        resp_ss = client.get(search_url, {'q': '"Preussisch Eylau"'})
        self.assertEqual(resp_ss.status_code, 200)
        html_ss = resp_ss.content.decode('utf-8')
        self.assertIn(place.get_absolute_url(), html_ss)
        self.assertIn(source.get_absolute_url(), html_ss)
        self.assertIn(citation.get_absolute_url(), html_ss)
        self.assertIn(story.get_absolute_url(), html_ss)
        self.assertIn(evt_birth.get_absolute_url(), html_ss)

        # Eszett in surname: "Grossmann" finds "Großmann"
        resp_gross = client.get(search_url, {'q': 'Grossmann'})
        self.assertContains(resp_gross, anna.get_absolute_url())

        # Full-text search inside HTML transcription body (English translation) & German original
        resp_cooper = client.get(search_url, {'q': 'cooper'})
        self.assertContains(resp_cooper, citation.get_absolute_url())
        self.assertContains(resp_cooper, 'English (Translation)')
        self.assertContains(resp_cooper, story.get_absolute_url())

        resp_schmied = client.get(search_url, {'q': 'Schmiedemeisters'})
        self.assertContains(resp_schmied, citation.get_absolute_url())
        self.assertContains(resp_schmied, 'German (Original)')

        # Event with NO location renders without NoReverseMatch and escapes XSS cleanly!
        resp_blacksmith = client.get(search_url, {'q': 'wheelwright'})
        self.assertEqual(resp_blacksmith.status_code, 200)
        bs_html = resp_blacksmith.content.decode('utf-8')
        self.assertIn(evt_no_loc.get_absolute_url(), bs_html)
        self.assertNotIn('<script>alert(1)</script>', bs_html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', bs_html)

        # Exclusion syntax (-cooper) excludes records containing cooper
        resp_excl = client.get(search_url, {'q': 'blacksmith -cooper'})
        self.assertEqual(resp_excl.status_code, 200)
        excl_html = resp_excl.content.decode('utf-8')
        self.assertIn(evt_no_loc.get_absolute_url(), excl_html)
        self.assertNotIn(citation.get_absolute_url(), excl_html)

        # Category filter (?type=citation) & language filter (?lang=de) & year filter
        resp_lang = client.get(search_url, {'q': 'Schmiedemeisters', 'type': 'citation', 'lang': 'de'})
        self.assertContains(resp_lang, citation.get_absolute_url())
        resp_wrong_lang = client.get(search_url, {'q': 'Schmiedemeisters', 'type': 'citation', 'lang': 'fr'})
        self.assertNotContains(resp_wrong_lang, citation.get_absolute_url())

        resp_year_hit = client.get(search_url, {'q': 'wheelwright', 'year_from': '1860', 'year_to': '1875'})
        self.assertContains(resp_year_hit, evt_no_loc.get_absolute_url())
        resp_year_miss = client.get(search_url, {'q': 'wheelwright', 'year_from': '1900', 'year_to': '1950'})
        self.assertNotContains(resp_year_miss, evt_no_loc.get_absolute_url())

        # Tag search finds Bavaria tag
        resp_tag = client.get(search_url, {'q': 'Bavaria', 'type': 'tag'})
        self.assertContains(resp_tag, tag.get_absolute_url())

        # 2-char query works; 1-char query shows friendly hint; hostile FTS punctuation never 500s
        resp_2c = client.get(search_url, {'q': '42'})
        self.assertEqual(resp_2c.status_code, 200)
        self.assertContains(resp_2c, citation.get_absolute_url())

        resp_1c = client.get(search_url, {'q': 'a'})
        self.assertEqual(resp_1c.status_code, 200)
        self.assertContains(resp_1c, 'at least 2 characters')

        for weird in ('"unclosed quote', 'foo:bar (baz)*^', '---', 'AND OR NOT'):
            r = client.get(search_url, {'q': weird})
            self.assertEqual(r.status_code, 200, f'Query failed: {weird}')

        # Quick-suggest JSON endpoint returns structured items
        suggest_resp = client.get(reverse('trees:tree.search_suggest', args=[self.search_tree.slug]), {'q': 'Mueller'})
        self.assertEqual(suggest_resp.status_code, 200)
        suggest_data = suggest_resp.json()
        self.assertGreaterEqual(suggest_data['total'], 2)
        self.assertTrue(any(it['url'] == johann.get_absolute_url() for it in suggest_data['items']))

        # No inline styles anywhere on search results page (strict CSP)
        self.assertNotIn('style="', resp_ss.content.decode('utf-8'))

    def test_search_strict_privacy_and_live_signal_sync(self):
        pub_person = self._add_person(self.search_tree, 'Public', 'Ancestor', 'male', '1850-1920')
        priv_person = self._add_person(
            self.search_tree, 'Hidden', 'Secretname', 'female', '1990-?',
            visibility=Visibility.PRIVATE,
        )
        priv_place = Place.objects.create(
            tree=self.search_tree,
            name='Clandestine Village',
            canonical_key='clandestine village',
        )
        Event.objects.create(
            tree=self.search_tree,
            event_type=EventType.cached('birth'),
            person=priv_person,
            place=priv_place,
            location='Clandestine Village',
            description='Confidential birth note.',
        )

        # Private-only citation (linked only to priv_person)
        src = Source.objects.create(
            tree=self.search_tree,
            source_type=SourceType.cached('other'),
            name='Archive Ledger',
        )
        priv_cite = Citation.objects.create(
            tree=self.search_tree,
            source=src,
            label='Private Record XYZ',
            notes='Contains confidential keyword ZephyrSecret.',
        )
        PersonCitation.objects.create(
            person=priv_person,
            citation=priv_cite,
            citation_role=CitationRole.cached('subject'),
        )

        # Mixed citation (linked to BOTH public and private person) — public viewer sees citation
        # but private person's name must NOT be searchable via or displayed on the citation!
        mixed_cite = Citation.objects.create(
            tree=self.search_tree,
            source=src,
            label='Shared Family Record',
            notes='General parish extract MixedMarker.',
        )
        PersonCitation.objects.create(
            person=pub_person,
            citation=mixed_cite,
            citation_role=CitationRole.cached('subject'),
        )
        PersonCitation.objects.create(
            person=priv_person,
            citation=mixed_cite,
            citation_role=CitationRole.cached('witness'),
        )

        # Unlisted & Private pages must NOT appear in public search
        unlisted_page = Page.objects.create(
            website=self.website,
            tree=self.search_tree,
            slug='hidden-royalty',
            title='Unlisted Chronicle',
            body_html='<p>Contains UnlistedKeywordOnly text.</p>',
            visibility=Visibility.UNLISTED,
        )
        private_page = Page.objects.create(
            website=self.website,
            tree=self.search_tree,
            slug='draft-story',
            title='Private Draft Story',
            body_html='<p>Contains PrivateDraftKeyword text.</p>',
            visibility=Visibility.PRIVATE,
        )

        search_url = reverse('trees:tree.search', args=[self.search_tree.slug])
        suggest_url = reverse('trees:tree.search_suggest', args=[self.search_tree.slug])

        # Anonymous viewer sees NOTHING private or unlisted
        anon = Client()
        for q, forbidden in (
            ('Secretname', priv_person.get_absolute_url()),
            ('Secretname', mixed_cite.get_absolute_url()),
            ('Clandestine', priv_place.get_absolute_url()),
            ('ZephyrSecret', priv_cite.get_absolute_url()),
            ('UnlistedKeywordOnly', unlisted_page.get_absolute_url()),
            ('PrivateDraftKeyword', private_page.get_absolute_url()),
        ):
            r = anon.get(search_url, {'q': q})
            self.assertEqual(r.status_code, 200)
            self.assertNotIn(forbidden, r.content.decode('utf-8'), f'Leaked {forbidden} for query {q}')
            sr = anon.get(suggest_url, {'q': q})
            self.assertFalse(
                any(it['url'] == forbidden for it in sr.json()['items']),
                f'Suggest leaked {forbidden} for query {q}',
            )

        # Mixed citation IS visible to anonymous viewer via public keyword, without leaking priv_person
        r_mixed = anon.get(search_url, {'q': 'MixedMarker'})
        mixed_html = r_mixed.content.decode('utf-8')
        self.assertIn(mixed_cite.get_absolute_url(), mixed_html)
        self.assertIn(pub_person.get_absolute_url(), mixed_html)
        self.assertNotIn(priv_person.get_absolute_url(), mixed_html)
        self.assertNotIn('Secretname', mixed_html)

        # Owner CAN search and see private person, private citation, and private/unlisted pages
        owner_client = Client()
        owner_client.force_login(self.owner)
        self.assertContains(owner_client.get(search_url, {'q': 'Secretname'}), priv_person.get_absolute_url())
        self.assertContains(owner_client.get(search_url, {'q': 'ZephyrSecret'}), priv_cite.get_absolute_url())
        self.assertContains(owner_client.get(search_url, {'q': 'UnlistedKeywordOnly'}), unlisted_page.get_absolute_url())

        # Live signal sync on edit & delete (without manual rebuild)
        pub_person.family_name = 'UpdatedSurnameLive'
        pub_person.save()
        self.assertContains(anon.get(search_url, {'q': 'UpdatedSurnameLive'}), pub_person.get_absolute_url())
        pub_person_url = pub_person.get_absolute_url()
        pub_person.delete()
        self.assertNotContains(anon.get(search_url, {'q': 'UpdatedSurnameLive'}), pub_person_url)


class MultiTreeTests(BaseTest):
    """Tests for multi-tree import, per-tree citations, active-tree navigation, and multi-tree UI."""

    def test_multi_job_gedcom_import_and_tree_slug_isolation(self):
        from trees.importers.base import GedcomImportJob
        from trees.importers.gedcom import run_import_pipeline
        from trees.importers.media import resolve_media_sources, ImportContext
        from trees.models import Place, SearchDocument

        ged_alpha = (
            '0 HEAD\n'
            '1 SOUR Test\n'
            '2 _TREE Alpha Family Tree\n'
            '1 CHAR UTF-8\n'
            '0 @I1@ INDI\n'
            '1 NAME Heinrich /Weber/\n'
            '2 GIVN Heinrich\n'
            '2 SURN Weber\n'
            '1 SEX M\n'
            '1 BIRT\n'
            '2 DATE 10 Jan 1820\n'
            '2 PLAC Neustadt, Deutschland\n'
            '0 TRLR\n'
        )
        ged_beta = (
            '0 HEAD\n'
            '1 SOUR Test\n'
            '2 _TREE Beta Collateral Tree\n'
            '1 CHAR UTF-8\n'
            '0 @I1@ INDI\n'
            '1 NAME Clara /Braun/\n'
            '2 GIVN Clara\n'
            '2 SURN Braun\n'
            '1 SEX F\n'
            '1 FAMS @F1@\n'
            '1 BIRT\n'
            '2 DATE 5 May 1810\n'
            '2 PLAC Neustadt, Deutschland\n'
            '0 @I2@ INDI\n'
            '1 NAME Otto /Braun/\n'
            '2 GIVN Otto\n'
            '2 SURN Braun\n'
            '1 SEX M\n'
            '1 FAMC @F1@\n'
            '1 BIRT\n'
            '2 DATE 12 Jun 1835\n'
            '2 PLAC Altdorf, Deutschland\n'
            '0 @I3@ INDI\n'
            '1 NAME Frida /Braun/\n'
            '2 GIVN Frida\n'
            '2 SURN Braun\n'
            '1 SEX F\n'
            '1 FAMC @F1@\n'
            '0 @I4@ INDI\n'
            '1 NAME Ernst /Braun/\n'
            '2 GIVN Ernst\n'
            '2 SURN Braun\n'
            '1 SEX M\n'
            '1 FAMC @F1@\n'
            '0 @F1@ FAM\n'
            '1 WIFE @I1@\n'
            '1 CHIL @I2@\n'
            '1 CHIL @I3@\n'
            '1 CHIL @I4@\n'
            '0 TRLR\n'
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            alpha_path = tmp / 'alpha.ged'
            beta_path = tmp / 'beta.ged'
            alpha_path.write_text(ged_alpha, encoding='utf-8')
            beta_path.write_text(ged_beta, encoding='utf-8')

            # Per-tree citation jpg directories should be discovered by fallback media resolver
            (tmp / 'citations' / 'alpha_slug' / 'jpg').mkdir(parents=True)
            (tmp / 'citations' / 'beta_slug' / 'jpg').mkdir(parents=True)
            with override_settings(CITATIONS_IMG_DIR=''):
                sources = resolve_media_sources(
                    plugins=[],
                    context=ImportContext(data_dir=tmp),
                )
            source_dirs = {s.source_dir.resolve() for s in sources}
            self.assertIn((tmp / 'citations' / 'alpha_slug' / 'jpg').resolve(), source_dirs)
            self.assertIn((tmp / 'citations' / 'beta_slug' / 'jpg').resolve(), source_dirs)

            jobs = [
                GedcomImportJob(
                    gedcom_path=alpha_path,
                    owner_username=self.owner.username,
                    tree_slug='alpha_slug',
                    visibility=Visibility.PRIVATE,
                ),
                GedcomImportJob(
                    gedcom_path=beta_path,
                    owner_username=self.owner.username,
                    tree_slug='beta_slug',
                    visibility=Visibility.PRIVATE,
                    me_person_spec='',
                ),
            ]
            imported = run_import_pipeline(
                plugins=[],
                jobs=jobs,
                options={'skip_site': True},
            )
            self.assertEqual(len(imported), 2)
            t_alpha, t_beta = imported
            self.assertEqual(t_alpha.name, 'Alpha Family Tree')
            self.assertEqual(t_beta.name, 'Beta Collateral Tree')
            self.assertIsNotNone(t_alpha.me_person)
            self.assertIsNone(t_beta.me_person)
            self.assertEqual(t_beta.root_person.given_name, 'Clara')

            # Shared place name ("Neustadt, Deutschland") creates isolated Place rows per tree
            self.assertEqual(Place.objects.filter(tree=t_alpha).count(), 1)
            self.assertEqual(Place.objects.filter(tree=t_beta).count(), 2)

            # Search index contains isolated records for both trees
            self.assertTrue(SearchDocument.objects.filter(tree=t_alpha, title__icontains='Weber').exists())
            self.assertFalse(SearchDocument.objects.filter(tree=t_alpha, title__icontains='Braun').exists())
            self.assertTrue(SearchDocument.objects.filter(tree=t_beta, title__icontains='Braun').exists())
            self.assertFalse(SearchDocument.objects.filter(tree=t_beta, title__icontains='Weber').exists())

    def test_active_tree_navigation_switcher_home_detail_and_search(self):
        website = Website.get_active()
        if website is None:
            website = Website.objects.create(code='test-multi', title='Multi Test')

        tree_one = Tree.objects.create(
            owner=self.owner,
            name='Primary Heritage Tree',
            visibility=Visibility.PRIVATE,
        )
        tree_two = Tree.objects.create(
            owner=self.owner,
            name='Secondary Research Tree',
            visibility=Visibility.PRIVATE,
        )
        p1 = Person.objects.create(
            tree=tree_one,
            gender=Gender.cached('male'),
            given_name='Anton',
            family_name='Primaryman',
            year_range='1800-1870',
        )
        tree_one.root_person = p1
        tree_one.me_person = p1
        tree_one.save()
        tree_one.update_direct_ancestors()

        p2_root = Person.objects.create(
            tree=tree_two,
            gender=Gender.cached('male'),
            given_name='Bruno',
            family_name='Secondaryroot',
            year_range='1790-1855',
        )
        p2_child1 = Person.objects.create(
            tree=tree_two,
            gender=Gender.cached('female'),
            given_name='Gretel',
            family_name='Secondarychild',
            year_range='1820-1890',
        )
        p2_child2 = Person.objects.create(
            tree=tree_two,
            gender=Gender.cached('male'),
            given_name='Konrad',
            family_name='Secondarychild',
            year_range='1822-1888',
        )
        p2_child3 = Person.objects.create(
            tree=tree_two,
            gender=Gender.cached('female'),
            given_name='Marta',
            family_name='Secondarychild',
            year_range='1825-1895',
        )
        tree_two.root_person = p2_root
        tree_two.me_person = None
        tree_two.save()
        tree_two.update_direct_ancestors()

        website.primary_tree = tree_one
        website.home_page = None
        website.require_login = False
        website.save()

        client = Client()
        client.force_login(self.owner)

        # 1. Home page shows BOTH trees when multiple trees are viewable
        home_resp = client.get(reverse('trees:home'))
        self.assertEqual(home_resp.status_code, 200)
        home_html = home_resp.content.decode('utf-8')
        self.assertIn(tree_one.name, home_html)
        self.assertIn(tree_two.name, home_html)
        self.assertIn('navTreeSwitcher', home_html)

        # 2. Visiting Tree #2 detail switches navbar Visualizations, Footer links, and Navbar Search to Tree #2
        t2_resp = client.get(tree_two.get_absolute_url())
        self.assertEqual(t2_resp.status_code, 200)
        t2_html = t2_resp.content.decode('utf-8')
        self.assertIn(tree_two.get_fan_url(), t2_html)
        self.assertIn(tree_two.get_map_url(), t2_html)
        self.assertIn(reverse('trees:place.index', args=[tree_two.slug]), t2_html)
        self.assertIn(reverse('trees:citation.index', args=[tree_two.slug]), t2_html)
        self.assertIn(reverse('trees:tree.search', args=[tree_two.slug]), t2_html)
        # Shallow-ancestry Tree #2 displays All People table including children not in root Ahnentafel
        self.assertIn('All People', t2_html)
        self.assertIn(p2_child1.get_absolute_url(), t2_html)
        self.assertIn(p2_child2.get_absolute_url(), t2_html)
        self.assertIn(p2_child3.get_absolute_url(), t2_html)

        # 3. Visiting a Person inside Tree #2 ALSO keeps navbar & footer scoped to Tree #2
        self.assertEqual(p2_child1.get_absolute_url(), f'/tree/{tree_two.slug}/person/{p2_child1.id}/')
        p2_resp = client.get(p2_child1.get_absolute_url())
        self.assertEqual(p2_resp.status_code, 200)
        p2_html = p2_resp.content.decode('utf-8')
        self.assertIn(f'href="{tree_two.get_fan_url()}"', p2_html)
        self.assertIn(f'href="{reverse("trees:place.index", args=[tree_two.slug])}"', p2_html)
        self.assertIn(f'action="{reverse("trees:tree.search", args=[tree_two.slug])}"', p2_html)
        self.assertNotIn('relation to me', p2_html)

        # 3b. Cross-tree URL mismatch returns 404 (entity from Tree #1 accessed under Tree #2 slug)
        self.assertEqual(
            client.get(reverse('trees:person.detail', args=[tree_two.slug, p1.id])).status_code,
            404,
        )
        src1 = Source.objects.create(tree=tree_one, source_type=SourceType.cached('other'), name='T1 Src')
        cite1 = Citation.objects.create(tree=tree_one, source=src1, label='T1 Cite')
        self.assertEqual(src1.get_absolute_url(), f'/tree/{tree_one.slug}/source/{src1.id}/')
        self.assertEqual(cite1.get_absolute_url(), f'/tree/{tree_one.slug}/citation/{cite1.id}/')
        self.assertEqual(
            client.get(reverse('trees:source.detail', args=[tree_two.slug, src1.id])).status_code,
            404,
        )
        self.assertEqual(
            client.get(reverse('trees:citation.detail', args=[tree_two.slug, cite1.id])).status_code,
            404,
        )

        # 3c. Zero extra DB queries when reversing entity URLs via Tree.slug_for_id() cache
        Tree.slug_for_id(tree_one.id)  # warm cache
        with self.assertNumQueries(0):
            self.assertEqual(p1.get_absolute_url(), f'/tree/{tree_one.slug}/person/{p1.id}/')
            self.assertEqual(p2_root.get_absolute_url(), f'/tree/{tree_two.slug}/person/{p2_root.id}/')
            self.assertEqual(src1.get_absolute_url(), f'/tree/{tree_one.slug}/source/{src1.id}/')
            self.assertEqual(cite1.get_absolute_url(), f'/tree/{tree_one.slug}/citation/{cite1.id}/')

        # 3d. Reserved slug 'add' is automatically avoided
        reserved_tree = Tree.objects.create(owner=self.owner, name='Add', visibility=Visibility.PRIVATE)
        self.assertNotEqual(reserved_tree.slug, 'add')
        reserved_tree.delete()

        # 4. Search inside Tree #2 shows cross-tree "Also search:" link to Tree #1 preserving query
        s_resp = client.get(reverse('trees:tree.search', args=[tree_two.slug]), {'q': 'Secondary'})
        self.assertEqual(s_resp.status_code, 200)
        s_html = s_resp.content.decode('utf-8')
        self.assertIn(p2_root.get_absolute_url(), s_html)
        self.assertNotIn(p1.get_absolute_url(), s_html)
        self.assertIn(f'{reverse("trees:tree.search", args=[tree_one.slug])}?q=Secondary', s_html)

        # 5. A user who can only view ONE tree does NOT see the multi-tree switcher dropdown
        Tree.objects.exclude(id__in=[tree_one.id, tree_two.id]).update(visibility=Visibility.PRIVATE)
        single_user = User.objects.create_user(username='single_tree_viewer', password='pw')
        TreeAccess.objects.create(
            tree=tree_two,
            user=single_user,
            role=TreeAccessRole.cached('viewer'),
            can_view_private=True,
        )
        single_client = Client()
        single_client.force_login(single_user)
        single_resp = single_client.get(tree_two.get_absolute_url())
        self.assertEqual(single_resp.status_code, 200)
        self.assertNotIn('navTreeSwitcher', single_resp.content.decode('utf-8'))

        # Shared viewer sees counts in /tree/
        idx_resp = single_client.get(reverse('trees:tree.index'))
        self.assertEqual(idx_resp.status_code, 200)
        self.assertContains(idx_resp, tree_two.name)
        self.assertContains(idx_resp, '>4<')


class TreeBreadcrumbsTests(BaseTest):
    def test_all_tree_scoped_url_patterns_are_explicitly_covered(self):
        from trees.breadcrumbs import EXCLUDED_TREE_URL_NAMES, HANDLED_TREE_URL_NAMES
        from trees.urls import urlpatterns

        tree_scoped_names = {
            p.name for p in urlpatterns
            if '<slug:tree_slug>' in str(p.pattern) and p.name
        }
        covered = HANDLED_TREE_URL_NAMES | EXCLUDED_TREE_URL_NAMES
        missing = tree_scoped_names - covered
        self.assertEqual(
            missing,
            set(),
            f'Tree-scoped URL names missing from trees/breadcrumbs.py: {sorted(missing)}',
        )
        self.assertIn('tree.detail', HANDLED_TREE_URL_NAMES)

    def test_breadcrumbs_omitted_on_non_tree_pages(self):
        from django.test import Client

        client = Client()
        client.force_login(self.owner)

        for url in (
            reverse('trees:home'),
            reverse('trees:contact'),
            reverse('trees:tree.index'),
        ):
            resp = client.get(url)
            self.assertEqual(resp.status_code, 200, url)
            self.assertNotIn('class="th-breadcrumbs"', resp.content.decode('utf-8'), url)

    def test_breadcrumbs_render_across_tree_scoped_pages(self):
        from django.test import Client
        import re

        client = Client()
        client.force_login(self.owner)

        person = Person.objects.filter(tree=self.tree).order_by('id').first()
        self.assertIsNotNone(person)
        family = Family.objects.filter(tree=self.tree).order_by('id').first()
        self.assertIsNotNone(family)
        event = Event.objects.filter(tree=self.tree, person=person).order_by('id').first()
        if event is None:
            event = Event.objects.create(
                tree=self.tree,
                person=person,
                event_type=EventType.cached('bir'),
                date_text='1890',
                location='Hamburg, Germany',
            )
        elif not event.location:
            event.location = 'Hamburg, Germany'
            event.save(update_fields=['location'])
        location_name = event.location
        Place.objects.get_or_create(tree=self.tree, name=location_name)

        tag = Tag.objects.create(tree=self.tree, atid='T99', name='origin:hamburg', label='Hamburg', slug='hamburg')
        source = Source.objects.create(
            tree=self.tree,
            source_type=SourceType.cached('other'),
            name='Hamburg Parish Register',
        )
        citation = Citation.objects.create(
            tree=self.tree,
            source=source,
            label='Baptism Entry 1890',
            locator='p. 12',
        )

        def _extract_crumbs(resp):
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode('utf-8')
            self.assertNotIn('th-cite-breadcrumb', html)
            m = re.search(r'<nav class="th-breadcrumbs"[^>]*>.*?</nav>', html, re.S)
            self.assertIsNotNone(m, 'Expected th-breadcrumbs nav in response')
            nav_html = m.group(0)
            items = re.findall(r'<li class="th-breadcrumb-item([^"]*)"[^>]*>\s*(?:<a href="([^"]+)"[^>]*>([^<]+)</a>|<span[^>]*>([^<]+)</span>)\s*</li>', nav_html)
            return [
                {
                    'current': 'is-current' in cls,
                    'url': href or None,
                    'label': (a_lbl or span_lbl).strip(),
                }
                for cls, href, a_lbl, span_lbl in items
            ]

        trees_root = {'current': False, 'url': reverse('trees:tree.index'), 'label': 'Trees'}
        home_root = {'current': False, 'url': reverse('trees:home'), 'label': 'Home'}
        tree_url = self.tree.get_absolute_url()
        tree_crumb = {'current': False, 'url': tree_url, 'label': self.tree.name}
        person_clean = ' '.join(person.name.split())

        # Tree detail (authenticated): Trees > Tree
        self.assertEqual(
            _extract_crumbs(client.get(tree_url)),
            [
                trees_root,
                {'current': True, 'url': None, 'label': self.tree.name},
            ],
        )

        # Tree detail & sub-page (anonymous on public tree): Home > Tree [> Person]
        self.tree.visibility = Visibility.PUBLIC
        self.tree.save(update_fields=['visibility'])
        anon_client = Client()
        self.assertEqual(
            _extract_crumbs(anon_client.get(tree_url)),
            [
                home_root,
                {'current': True, 'url': None, 'label': self.tree.name},
            ],
        )
        self.assertEqual(
            _extract_crumbs(anon_client.get(self.tree.get_fan_url())),
            [
                home_root,
                tree_crumb,
                {'current': True, 'url': None, 'label': 'Fan Chart'},
            ],
        )

        # Person detail: Trees > Tree > Person
        crumbs = _extract_crumbs(client.get(person.get_absolute_url()))
        self.assertEqual(
            crumbs,
            [
                trees_root,
                tree_crumb,
                {'current': True, 'url': None, 'label': person_clean},
            ],
        )

        # Person Ahnentafel: Trees > Tree > Person > Ahnentafel
        crumbs = _extract_crumbs(client.get(reverse('trees:person.tafel', args=[self.tree.slug, person.id])))
        self.assertEqual(
            crumbs,
            [
                trees_root,
                tree_crumb,
                {'current': False, 'url': person.get_absolute_url(), 'label': person_clean},
                {'current': True, 'url': None, 'label': 'Ahnentafel'},
            ],
        )

        # Person-centered Fan Chart: Trees > Tree > Person > Fan Chart
        crumbs = _extract_crumbs(client.get(person.get_fan_url()))
        self.assertEqual(
            crumbs,
            [
                trees_root,
                tree_crumb,
                {'current': False, 'url': person.get_absolute_url(), 'label': person_clean},
                {'current': True, 'url': None, 'label': 'Fan Chart'},
            ],
        )

        # Tree-level Fan Chart & Map & Search & Indexes
        for url, expected_leaf in (
            (self.tree.get_fan_url(), 'Fan Chart'),
            (self.tree.get_map_url(), 'Ancestor Map'),
            (reverse('trees:tree.search', args=[self.tree.slug]), 'Search'),
            (reverse('trees:place.index', args=[self.tree.slug]), 'Places'),
            (reverse('trees:tag.index', args=[self.tree.slug]), 'Tags'),
            (reverse('trees:source.index', args=[self.tree.slug]), 'Sources'),
            (reverse('trees:citation.index', args=[self.tree.slug]), 'Citations'),
            (reverse('trees:tree.change', args=[self.tree.slug]), 'Edit Tree'),
        ):
            crumbs = _extract_crumbs(client.get(url))
            self.assertEqual(
                crumbs,
                [
                    trees_root,
                    tree_crumb,
                    {'current': True, 'url': None, 'label': expected_leaf},
                ],
                url,
            )

        # Location detail: Trees > Tree > Places > Location
        crumbs = _extract_crumbs(client.get(reverse('trees:location.detail', args=[self.tree.slug, location_name])))
        self.assertEqual(
            crumbs,
            [
                trees_root,
                tree_crumb,
                {'current': False, 'url': reverse('trees:place.index', args=[self.tree.slug]), 'label': 'Places'},
                {'current': True, 'url': None, 'label': location_name},
            ],
        )

        # Tag detail: Trees > Tree > Tags > Tag display_label
        crumbs = _extract_crumbs(client.get(tag.get_absolute_url()))
        self.assertEqual(
            crumbs,
            [
                trees_root,
                tree_crumb,
                {'current': False, 'url': reverse('trees:tag.index', args=[self.tree.slug]), 'label': 'Tags'},
                {'current': True, 'url': None, 'label': 'Hamburg'},
            ],
        )

        # Source detail: Trees > Tree > Sources > Source
        crumbs = _extract_crumbs(client.get(source.get_absolute_url()))
        self.assertEqual(
            crumbs,
            [
                trees_root,
                tree_crumb,
                {'current': False, 'url': reverse('trees:source.index', args=[self.tree.slug]), 'label': 'Sources'},
                {'current': True, 'url': None, 'label': source.name},
            ],
        )

        # Citation detail: Trees > Tree > Citations > Source > Citation label
        crumbs = _extract_crumbs(client.get(citation.get_absolute_url()))
        self.assertEqual(
            crumbs,
            [
                trees_root,
                tree_crumb,
                {'current': False, 'url': reverse('trees:citation.index', args=[self.tree.slug]), 'label': 'Citations'},
                {'current': False, 'url': source.get_absolute_url(), 'label': source.name},
                {'current': True, 'url': None, 'label': 'Baptism Entry 1890'},
            ],
        )

        # Citation detail when label duplicates source name falls back to locator (avoids repetition)
        dup_cite = Citation.objects.create(
            tree=self.tree,
            source=source,
            label=source.name,
            locator='p. 42, Slide 7',
        )
        dup_crumbs = _extract_crumbs(client.get(dup_cite.get_absolute_url()))
        self.assertEqual(
            dup_crumbs,
            [
                trees_root,
                tree_crumb,
                {'current': False, 'url': reverse('trees:citation.index', args=[self.tree.slug]), 'label': 'Citations'},
                {'current': False, 'url': source.get_absolute_url(), 'label': source.name},
                {'current': True, 'url': None, 'label': 'p. 42, Slide 7'},
            ],
        )

        # Family detail & Event detail
        fam_crumbs = _extract_crumbs(client.get(family.get_absolute_url()))
        self.assertEqual(fam_crumbs[:2], [trees_root, tree_crumb])
        self.assertTrue(fam_crumbs[-1]['current'])

        evt_crumbs = _extract_crumbs(client.get(event.get_absolute_url()))
        self.assertEqual(evt_crumbs[:3], [trees_root, tree_crumb, {'current': False, 'url': person.get_absolute_url(), 'label': person_clean}])
        self.assertTrue(evt_crumbs[-1]['current'])

    def test_build_tree_breadcrumbs_uses_zero_db_queries(self):
        from types import SimpleNamespace
        from trees.breadcrumbs import build_tree_breadcrumbs

        person = Person.objects.filter(tree=self.tree).order_by('id').first()
        Tree.slug_for_id(self.tree.id)  # warm slug cache
        fake_req = SimpleNamespace(
            user=self.owner,
            resolver_match=SimpleNamespace(
                url_name='person.tafel',
                kwargs={'tree_slug': self.tree.slug, 'person_id': person.id},
            ),
        )
        ctx = {'request': fake_req, 'tree': self.tree, 'person': person}
        with self.assertNumQueries(0):
            crumbs = build_tree_breadcrumbs(ctx)
        self.assertEqual(len(crumbs), 4)
        self.assertEqual(crumbs[0]['label'], 'Trees')
        self.assertEqual(crumbs[-1]['label'], 'Ahnentafel')


class LaunchReadinessTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.tree.visibility = Visibility.PUBLIC
        self.tree.save(update_fields=['visibility'])
        self.website = Website.get_active()
        self.website.title = 'Archival Test Showcase'
        self.website.subtitle = 'Genealogy & Historical Records'
        self.website.primary_tree = self.tree
        self.website.require_login = False
        self.website.save()

    def test_csp_header_and_zero_inline_handlers(self):
        person = Person.objects.filter(tree=self.tree, visibility=Visibility.PUBLIC).order_by('id').first()
        self.assertIsNotNone(person)
        client = Client()
        for url in (
            reverse('trees:home'),
            reverse('login'),
            person.get_absolute_url(),
            person.get_mini_tree_url(),
            self.tree.get_fan_url(),
            self.tree.get_map_url(),
        ):
            resp = client.get(url)
            self.assertEqual(resp.status_code, 200, url)
            csp = resp.headers.get('Content-Security-Policy', '')
            self.assertIn("default-src 'none'", csp, url)
            self.assertIn("script-src 'self'", csp, url)
            self.assertIn("style-src 'self'", csp, url)
            self.assertIn("connect-src 'self'", csp, url)
            self.assertIn("frame-ancestors 'none'", csp, url)
            html = resp.content.decode('utf-8')
            self.assertNotIn('onsubmit=', html, url)
            self.assertNotIn('onchange=', html, url)
            self.assertNotIn('style="max-width:5em"', html, url)

    def test_protected_media_view_and_nginx_config(self):
        from trees.deployments import DeploymentSpec, render_nginx_conf

        with tempfile.TemporaryDirectory() as tmp_dir:
            media_root = Path(tmp_dir)
            (media_root / 'citations').mkdir(parents=True)
            sample = media_root / 'citations' / 'sample.jpg'
            sample.write_bytes(b'\xff\xd8\xff\xe0fake-jpeg')

            with override_settings(MEDIA_ROOT=str(media_root), REQUIRE_LOGIN=True, ON_SERVER=False):
                anon = Client()
                r_anon = anon.get('/media/citations/sample.jpg')
                self.assertEqual(r_anon.status_code, 302)
                self.assertIn('/login/', r_anon['Location'])

                authed = Client()
                authed.force_login(self.owner)
                r_ok = authed.get('/media/citations/sample.jpg')
                self.assertEqual(r_ok.status_code, 200)
                self.assertIn('private', r_ok.headers.get('Cache-Control', ''))
                self.assertEqual(r_ok.headers.get('X-Content-Type-Options'), 'nosniff')
                r_ok.close()

                # Path traversal must fail with 404
                r_trav = authed.get('/media/../../manage.py')
                self.assertEqual(r_trav.status_code, 404)

            with override_settings(MEDIA_ROOT=str(media_root), REQUIRE_LOGIN=True, ON_SERVER=True):
                authed = Client()
                authed.force_login(self.owner)
                r_accel = authed.get('/media/citations/sample.jpg')
                self.assertEqual(r_accel.status_code, 200)
                self.assertEqual(r_accel.content, b'')
                self.assertEqual(
                    r_accel.headers.get('X-Accel-Redirect'),
                    '/_protected_media/citations/sample.jpg',
                )
                self.assertEqual(r_accel.headers.get('Content-Type'), 'image/jpeg')
                self.assertIn('private', r_accel.headers.get('Cache-Control', ''))

        priv_nginx = render_nginx_conf(DeploymentSpec(
            slug='privsite',
            domain='priv.example.com',
            title='Private Archive',
            require_login=True,
        ))
        self.assertIn('location /_protected_media/', priv_nginx)
        self.assertIn('internal;', priv_nginx)
        self.assertNotIn('location /media/', priv_nginx)
        self.assertIn('gzip on;', priv_nginx)
        self.assertIn('X-Content-Type-Options "nosniff"', priv_nginx)

        pub_nginx = render_nginx_conf(DeploymentSpec(
            slug='pubsite',
            domain='pub.example.com',
            title='Public Showcase',
            require_login=False,
        ))
        self.assertIn('location /media/', pub_nginx)
        self.assertNotIn('location /_protected_media/', pub_nginx)
        self.assertIn('gzip on;', pub_nginx)

    def test_robots_txt_and_sitemap_xml_visibility(self):
        import xml.etree.ElementTree as ET

        pub_person = Person.objects.filter(tree=self.tree, visibility=Visibility.PUBLIC).order_by('id').first()
        priv_person = Person.objects.create(
            tree=self.tree,
            given_name='Hidden',
            family_name='Person',
            gender_code='male',
            visibility=Visibility.PRIVATE,
        )
        pub_page = Page.objects.create(
            website=self.website,
            slug='public-story',
            title='Public Story',
            body_html='<p>A public historical essay.</p>',
            visibility=Visibility.PUBLIC,
        )
        unlisted_page = Page.objects.create(
            website=self.website,
            slug='secret-draft',
            title='Unlisted Draft',
            body_html='<p>Not for sitemap.</p>',
            visibility=Visibility.UNLISTED,
        )
        priv_tree = Tree.objects.create(
            owner=self.owner,
            name='Private Research Tree',
            slug='private-research-tree',
            visibility=Visibility.PRIVATE,
        )

        client = Client()
        r_robots = client.get('/robots.txt')
        self.assertEqual(r_robots.status_code, 200)
        self.assertIn('Allow: /', r_robots.content.decode('utf-8'))
        self.assertIn('Sitemap:', r_robots.content.decode('utf-8'))

        r_sitemap = client.get('/sitemap.xml')
        self.assertEqual(r_sitemap.status_code, 200)
        self.assertIn('application/xml', r_sitemap['Content-Type'])
        xml_text = r_sitemap.content.decode('utf-8')
        root = ET.fromstring(xml_text)
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        locs = {el.text for el in root.findall('sm:url/sm:loc', ns)}

        self.assertTrue(any(loc.endswith(pub_person.get_absolute_url()) for loc in locs))
        self.assertTrue(any(loc.endswith(pub_page.get_absolute_url()) for loc in locs))
        self.assertFalse(any(loc.endswith(priv_person.get_absolute_url()) for loc in locs))
        self.assertFalse(any(loc.endswith(unlisted_page.get_absolute_url()) for loc in locs))
        self.assertFalse(any(priv_tree.slug in loc for loc in locs))

        # Private deployment: robots.txt returns 200 Disallow: / (not login redirect), sitemap returns 404
        with override_settings(REQUIRE_LOGIN=True):
            r_priv_robots = client.get('/robots.txt')
            self.assertEqual(r_priv_robots.status_code, 200)
            self.assertEqual(r_priv_robots.content.decode('utf-8').strip(), 'User-agent: *\nDisallow: /')

            r_priv_sitemap = client.get('/sitemap.xml')
            self.assertEqual(r_priv_sitemap.status_code, 404)

    def test_seo_meta_canonical_and_open_graph_tags(self):
        person = Person.objects.filter(tree=self.tree, visibility=Visibility.PUBLIC).order_by('id').first()
        pub_page = Page.objects.create(
            website=self.website,
            slug='og-story',
            title='Village Chronicle',
            summary='Records from the old parish register.',
            body_html='<p>Details here.</p>',
            pub_date=datetime.date(2024, 5, 1),
            visibility=Visibility.PUBLIC,
        )
        unlisted_page = Page.objects.create(
            website=self.website,
            slug='og-unlisted',
            title='Unlisted Note',
            body_html='<p>Quiet note.</p>',
            visibility=Visibility.UNLISTED,
        )

        client = Client()
        r_person = client.get(person.get_absolute_url())
        self.assertEqual(r_person.status_code, 200)
        p_html = r_person.content.decode('utf-8')
        self.assertIn('<link rel="canonical"', p_html)
        self.assertIn('<meta property="og:type" content="profile"/>', p_html)
        self.assertIn(person.name, p_html)
        self.assertNotIn('noindex, nofollow', p_html)

        r_story = client.get(pub_page.get_absolute_url())
        self.assertEqual(r_story.status_code, 200)
        s_html = r_story.content.decode('utf-8')
        self.assertIn('<meta property="og:type" content="article"/>', s_html)
        self.assertIn('<meta property="article:published_time" content="2024-05-01"/>', s_html)
        self.assertIn('Records from the old parish register.', s_html)
        self.assertNotIn('noindex, nofollow', s_html)

        r_unlisted = client.get(unlisted_page.get_absolute_url())
        self.assertEqual(r_unlisted.status_code, 200)
        self.assertIn('<meta name="robots" content="noindex, nofollow"/>', r_unlisted.content.decode('utf-8'))

        with override_settings(REQUIRE_LOGIN=True):
            authed = Client()
            authed.force_login(self.owner)
            r_priv = authed.get(reverse('trees:home'))
            self.assertEqual(r_priv.status_code, 200)
            self.assertIn('<meta name="robots" content="noindex, nofollow"/>', r_priv.content.decode('utf-8'))

    def test_custom_error_pages_404_403_500(self):
        from django.test import RequestFactory
        from django.views.defaults import permission_denied, server_error

        with override_settings(DEBUG=False, ALLOWED_HOSTS=['testserver']):
            client = Client()
            r404 = client.get('/this-route-does-not-exist-anywhere/')
            self.assertEqual(r404.status_code, 404)
            html404 = r404.content.decode('utf-8')
            self.assertIn('th-error-card', html404)
            self.assertIn('Page Not Found', html404)

            rf = RequestFactory()
            req403 = rf.get('/forbidden/')
            req403.user = self.owner
            r403 = permission_denied(req403, exception=Exception('forbidden'))
            self.assertEqual(r403.status_code, 403)
            self.assertIn('th-error-card', r403.content.decode('utf-8'))

            req500 = rf.get('/boom/')
            with self.assertNumQueries(0):
                r500 = server_error(req500)
            self.assertEqual(r500.status_code, 500)
            html500 = r500.content.decode('utf-8')
            self.assertIn('th-error-card', html500)
            self.assertIn('Something Went Wrong', html500)


class ArchivalAndResearchPolishTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.tree.visibility = Visibility.PUBLIC
        self.tree.save(update_fields=['visibility'])

    def test_lightbox_markup_and_lazy_loading(self):
        person = Person.objects.filter(tree=self.tree, visibility=Visibility.PUBLIC).order_by('id').first()
        evt = Event.objects.filter(person=person).order_by('id').first()
        source = Source.objects.create(tree=self.tree, name='Parish Register 1800', source_type_code='church_register')
        citation = Citation.objects.create(tree=self.tree, source=source, label='Entry 12', locator='p. 12')
        Transcription.objects.create(
            citation=citation,
            language_code='de',
            transcription_type_code='original',
            body_html='<p>Eintrag 12</p>',
        )
        CitationImage.objects.create(
            citation=citation,
            image='citations/sample_scan.jpg',
            original_filename='sample_scan.jpg',
            caption='Register page 12',
        )
        EventCitation.objects.create(
            event=evt,
            citation=citation,
            evidence_type_code='primary',
            confidence_code='high',
        )

        client = Client()
        r_cite = client.get(citation.get_absolute_url())
        self.assertEqual(r_cite.status_code, 200)
        cite_html = r_cite.content.decode('utf-8')
        self.assertIn('lightbox.js', cite_html)
        self.assertIn('data-th-lightbox="1"', cite_html)
        self.assertIn(f'data-th-lightbox-group="cite-{citation.id}"', cite_html)

        r_person = client.get(person.get_absolute_url())
        self.assertEqual(r_person.status_code, 200)
        p_html = r_person.content.decode('utf-8')
        self.assertIn('data-th-lightbox="1"', p_html)
        self.assertIn('loading="lazy"', p_html)

    def test_relationship_finder_ui_and_redirect(self):
        people = list(Person.objects.filter(tree=self.tree, visibility=Visibility.PUBLIC).order_by('id')[:2])
        self.assertEqual(len(people), 2)
        priv = Person.objects.create(
            tree=self.tree,
            given_name='Secret',
            family_name='Relative',
            gender_code='male',
            visibility=Visibility.PRIVATE,
        )

        anon = Client()
        r_finder = anon.get(reverse('trees:tree.relation', args=[self.tree.slug]))
        self.assertEqual(r_finder.status_code, 200)
        html = r_finder.content.decode('utf-8')
        self.assertIn('id="rel-finder-form"', html)
        self.assertIn('relation_finder.js', html)
        self.assertIn('Relationship Finder', html)
        self.assertNotIn('Secret Relative', html)

        # Query-param redirect to canonical two-person relation URL
        r_redir = anon.get(
            reverse('trees:tree.relation', args=[self.tree.slug]) + f'?a={people[0].id}&b={people[1].id}'
        )
        self.assertEqual(r_redir.status_code, 302)
        self.assertEqual(
            r_redir['Location'],
            reverse('trees:person.relation', args=[self.tree.slug, people[0].id, people[1].id]),
        )

        # Direct two-person relation view pre-populates picker JSON
        r_pair = anon.get(reverse('trees:person.relation', args=[self.tree.slug, people[0].id, people[1].id]))
        self.assertEqual(r_pair.status_code, 200)
        picker_data = r_pair.context['relation_finder_data']
        self.assertEqual(picker_data['lhs_id'], people[0].id)
        self.assertEqual(picker_data['rhs_id'], people[1].id)
        self.assertNotIn(priv.id, {p['id'] for p in picker_data['people']})

    def test_research_audit_detects_anomalies_and_respects_privacy(self):
        # Chronology anomaly: death before birth
        bad_person = Person.objects.create(
            tree=self.tree,
            given_name='Chrono',
            family_name='Bug',
            gender_code='male',
            birth_date=datetime.date(1850, 5, 1),
            death_date=datetime.date(1840, 1, 1),
            year_range='1850-1840',
            visibility=Visibility.PUBLIC,
        )
        # Private chronology anomaly (must NOT leak to anonymous)
        priv_bad = Person.objects.create(
            tree=self.tree,
            given_name='Private',
            family_name='Anomaly',
            gender_code='female',
            birth_date=datetime.date(1990, 5, 1),
            death_date=datetime.date(1980, 1, 1),
            year_range='1990-1980',
            visibility=Visibility.PRIVATE,
        )
        # Potential duplicate pair
        Person.objects.create(
            tree=self.tree,
            given_name='Johann',
            family_name='Duplikat',
            gender_code='male',
            birth_date=datetime.date(1810, 3, 1),
            year_range='1810-?',
            visibility=Visibility.PUBLIC,
        )
        Person.objects.create(
            tree=self.tree,
            given_name='Johann Friedrich',
            family_name='Duplikat',
            gender_code='male',
            birth_date=datetime.date(1811, 4, 1),
            year_range='1811-?',
            visibility=Visibility.PUBLIC,
        )
        # Unlinked & scan-only citation
        src = Source.objects.create(tree=self.tree, name='Audit Source', source_type_code='church_register')
        cite = Citation.objects.create(tree=self.tree, source=src, label='Unlinked Scan')
        CitationImage.objects.create(citation=cite, image='citations/untranscribed.jpg')

        # Unmapped place with a visible event
        place = Place.objects.create(tree=self.tree, name='Unmapped Village, Prussia')
        Event.objects.create(
            tree=self.tree,
            person=bad_person,
            event_type_code='residence',
            location=place.name,
            place=place,
        )

        # Anonymous viewer sees public issues only
        anon = Client()
        r_anon = anon.get(reverse('trees:tree.audit', args=[self.tree.slug]))
        self.assertEqual(r_anon.status_code, 200)
        anon_html = r_anon.content.decode('utf-8')
        self.assertIn('Death before birth', anon_html)
        self.assertIn('Chrono Bug', anon_html)
        self.assertIn('Duplikat', anon_html)
        self.assertIn('Unlinked Scan', anon_html)
        self.assertIn('Unmapped Village, Prussia', anon_html)
        self.assertNotIn('Private Anomaly', anon_html)

        # Owner sees private person anomaly too
        owner_client = Client()
        owner_client.force_login(self.owner)
        r_owner = owner_client.get(reverse('trees:tree.audit', args=[self.tree.slug]))
        self.assertEqual(r_owner.status_code, 200)
        self.assertIn('Private Anomaly', r_owner.content.decode('utf-8'))
        self.assertGreaterEqual(r_owner.context['audit']['summary']['chronology_errors'], 2)

        # Section filters all render cleanly
        for sec in ('chronology', 'duplicates', 'citations', 'brick_walls', 'places'):
            r_sec = anon.get(reverse('trees:tree.audit', args=[self.tree.slug]) + f'?section={sec}')
            self.assertEqual(r_sec.status_code, 200)

    def test_citation_and_source_index_filtering_and_pagination(self):
        person = Person.objects.filter(tree=self.tree, visibility=Visibility.PUBLIC).order_by('id').first()
        src_church = Source.objects.create(tree=self.tree, name='Alpha Church Book', source_type_code='church_register')
        src_census = Source.objects.create(tree=self.tree, name='Beta Census 1880', source_type_code='census')

        # Create 54 extra empty sources so source.index spans 2 pages (56 total)
        Source.objects.bulk_create([
            Source(tree=self.tree, name=f'Extra Register {i:02d}', source_type_code='other')
            for i in range(54)
        ])

        # Create 55 citations across the two main sources
        cites = []
        for i in range(55):
            c = Citation.objects.create(
                tree=self.tree,
                source=src_church if i < 50 else src_census,
                label=f'Record Entry {i:02d}',
                locator=f'p. {i + 1}',
                date=datetime.date(1800 + i, 1, 1),
                date_text=str(1800 + i),
            )
            cites.append(c)

        # Attach transcription to cite 0, scan-only to cite 1, and link cite 0 to person
        Transcription.objects.create(
            citation=cites[0],
            language_code='de',
            transcription_type_code='original',
            body_html='<p>Text</p>',
        )
        CitationImage.objects.create(citation=cites[0], image='citations/c0.jpg')
        CitationImage.objects.create(citation=cites[1], image='citations/c1.jpg')
        PersonCitation.objects.create(
            person=person,
            citation=cites[0],
            citation_role_code='subject',
            evidence_type_code='primary',
            confidence_code='high',
        )

        client = Client()
        cite_url = reverse('trees:citation.index', args=[self.tree.slug])
        r_p1 = client.get(cite_url)
        self.assertEqual(r_p1.status_code, 200)
        self.assertEqual(len(r_p1.context['citations']), 50)
        self.assertEqual(r_p1.context['paginator'].num_pages, 2)

        r_p2 = client.get(cite_url + '?page=2')
        self.assertEqual(r_p2.status_code, 200)
        self.assertEqual(len(r_p2.context['citations']), 5)

        r_scans = client.get(cite_url + '?status=scans')
        self.assertEqual(r_scans.context['filtered_count'], 2)

        r_scan_only = client.get(cite_url + '?status=scan_only')
        self.assertEqual(r_scan_only.context['filtered_count'], 1)

        r_trans = client.get(cite_url + '?status=transcriptions')
        self.assertEqual(r_trans.context['filtered_count'], 1)

        r_unlinked = client.get(cite_url + '?status=unlinked')
        self.assertEqual(r_unlinked.context['filtered_count'], 54)

        r_type = client.get(cite_url + '?source_type=census')
        self.assertEqual(r_type.context['filtered_count'], 5)

        r_q = client.get(cite_url + '?q=Record+Entry+52')
        self.assertEqual(r_q.context['filtered_count'], 1)

        # Source index pagination & filtering
        src_url = reverse('trees:source.index', args=[self.tree.slug])
        rs_p1 = client.get(src_url)
        self.assertEqual(rs_p1.status_code, 200)
        self.assertEqual(len(rs_p1.context['sources']), 50)
        self.assertEqual(rs_p1.context['paginator'].num_pages, 2)

        rs_cited = client.get(src_url + '?status=cited&sort=citations')
        self.assertEqual(rs_cited.context['filtered_count'], 2)
        self.assertEqual(rs_cited.context['sources'][0].id, src_church.id)

        rs_empty = client.get(src_url + '?status=empty')
        self.assertEqual(rs_empty.context['filtered_count'], 54)


class DeclarativeConfigTests(BaseTest):
    """Tests for YAML/TOML declarative configuration, validation, scaffolding, demo data, and zero-.env startup."""

    def _write_minimal_gedcom(self, path: Path) -> None:
        path.write_text(
            '0 HEAD\n'
            '1 SOUR Test\n'
            '1 CHAR UTF-8\n'
            '0 @I1@ INDI\n'
            '1 NAME Clara Elise /Aldridge/\n'
            '1 SEX F\n'
            '1 BIRT\n'
            '2 DATE 14 SEP 1904\n'
            '2 PLAC OldTown, Testland\n'
            '1 CHR\n'
            '2 DATE 20 SEP 1904\n'
            '2 PLAC OldTown, Testland\n'
            '1 DEAT\n'
            '2 DATE 22 NOV 1986\n'
            '2 PLAC OldTown, Testland\n'
            '0 TRLR\n',
            encoding='utf-8',
        )

    def test_yaml_config_and_zero_python_pipeline(self):
        import tempfile
        from trees.config_loader import (
            DeclarativeDataPlugin,
            load_data_repo_config,
            load_deployment_config,
            validate_data_dir,
        )
        from trees.deployments import discover_deployments
        from trees.importers.gedcom import run_import_pipeline
        from trees.models import MenuItem, Page, Person, Tag, TreeAccess

        viewer = User.objects.create_user(username='yamlviewer', password='pw')
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            ged_path = data_dir / 'family.ged'
            self._write_minimal_gedcom(ged_path)

            # Shared config.yaml
            (data_dir / 'config.yaml').write_text(
                'citations_dir: citations\n'
                'gedcom_replacements:\n'
                '  - pattern: "OldTown, Testland"\n'
                '    replace: "Heidelberg, Baden, Germany"\n'
                'geo_region_rules:\n'
                '  Germany: [heidelberg, baden]\n'
                'surname_origin_overrides:\n'
                '  Aldridge: eng\n'
                'shares:\n'
                '  - username: yamlviewer\n'
                '    role: viewer\n'
                '    can_view_private: true\n'
                'server_defaults:\n'
                '  host: 203.0.113.10\n'
                '  user: deploy\n'
                '  remote_group: www-data\n'
                '  ssh_port: 2222\n',
                encoding='utf-8',
            )

            # Deployment YAML + page bundle + citation XML
            dep_dir = data_dir / 'deployments' / 'sample'
            home_dir = dep_dir / 'pages' / 'home'
            home_dir.mkdir(parents=True)
            (home_dir / 'body.html').write_text('<p>Welcome [[person:Clara Elise Aldridge 1904]]</p>', encoding='utf-8')

            cite_xml_dir = data_dir / 'citations' / 'sample-tree' / 'xml'
            cite_xml_dir.mkdir(parents=True)
            (cite_xml_dir / '1904_Aldridge_ClaraElise_Baptism_Heidelberg.xml').write_text(
                '<record><source><title>Heidelberg Parish</title><date>20 Sep 1904</date></source>'
                '<bodies><body lang="en">Baptism of Clara Elise Aldridge.</body></bodies></record>',
                encoding='utf-8',
            )

            (dep_dir / 'deployment.yaml').write_text(
                'domain: sample.example.com\n'
                'title: Sample Archive\n'
                'contact:\n'
                '  name: Archivist\n'
                '  email: archivist@example.com\n'
                'home_page: home\n'
                'primary_tree: Sample Family Tree\n'
                'trees:\n'
                '  - gedcom: family.ged\n'
                '    owner: ' + self.owner.username + '\n'
                '    name: Sample Family Tree\n'
                '    slug: sample-tree\n'
                '    visibility: public\n'
                '    root_person: "Clara Elise Aldridge 1904"\n'
                '    me_person: false\n'
                'pages:\n'
                '  - slug: home\n'
                '    title: Welcome\n'
                '    pub_date: 2024-05-01\n'
                'menu:\n'
                '  - label: Tree\n'
                '    preset: tree\n'
                '    sort_order: 5\n'
                '  - label: Visualizations\n'
                '    preset: visualizations\n'
                '    sort_order: 10\n'
                '  - label: Contact\n'
                '    type: contact\n'
                '    sort_order: 20\n'
                'server:\n'
                '  project_dir: /var/www/sample.example.com\n'
                'options:\n'
                '  grant_viewers: true\n',
                encoding='utf-8',
            )

            repo_cfg, deps, errors = validate_data_dir(data_dir)
            self.assertEqual(errors, [])
            self.assertEqual(len(deps), 1)
            self.assertEqual(repo_cfg.server_defaults['ssh_port'], 2222)

            discovered = discover_deployments(data_dir=data_dir)
            self.assertIn('sample', discovered)
            spec = discovered['sample']
            self.assertEqual(spec.server.host, '203.0.113.10')
            self.assertEqual(spec.server.ssh_port, 2222)
            self.assertEqual(spec.contact_name, 'Archivist')
            self.assertEqual(spec.pages[0].page_dir, home_dir.resolve())
            self.assertEqual(
                [c.label for c in spec.menu_items[0].children],
                ['Info', 'People', 'Tags', 'Places', 'Citations', 'Sources'],
            )
            self.assertEqual(len(spec.menu_items[1].children), 12)

            trees = run_import_pipeline(data_dir=data_dir, deployment=spec)
            self.assertEqual(len(trees), 1)
            t = trees[0]
            self.assertEqual(t.slug, 'sample-tree')
            person = Person.objects.get(tree=t, atid='@I1@')
            # Standard GEDCOM NAME fallback + CHR event + regex replacement
            self.assertEqual(person.given_name, 'Clara Elise')
            self.assertEqual(person.family_name, 'Aldridge')
            self.assertTrue(person.event_set.filter(event_type_code='baptism').exists())
            self.assertTrue(person.event_set.filter(location='Heidelberg, Baden, Germany').exists())
            # Declarative lob:: / sur:: tags, citations, shares, pages, menu
            self.assertTrue(Tag.objects.filter(tree=t, name='lob::ger').exists())
            self.assertTrue(Tag.objects.filter(tree=t, name='sur::eng').exists())
            self.assertEqual(t.citation_set.count(), 1)
            self.assertTrue(TreeAccess.objects.filter(tree=t, user=viewer).exists())
            self.assertTrue(Page.objects.filter(slug='home').exists())
            self.assertEqual(MenuItem.objects.count(), 21)

    def test_toml_config_and_validation_errors(self):
        import tempfile
        from trees.config_loader import ConfigValidationError, load_deployment_config, validate_data_dir

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            self._write_minimal_gedcom(data_dir / 'tree.ged')
            (data_dir / 'config.toml').write_text(
                'surname_origin_overrides = { Aldridge = "eng" }\n'
                '[server_defaults]\n'
                'host = "198.51.100.5"\n'
                'user = "deploy"\n',
                encoding='utf-8',
            )
            dep_dir = data_dir / 'deployments' / 'tomltest'
            dep_dir.mkdir(parents=True)
            cfg = dep_dir / 'deployment.toml'
            cfg.write_text(
                'domain = "toml.example.com"\n'
                'title = "TOML Site"\n'
                '[[trees]]\n'
                'gedcom = "tree.ged"\n'
                'owner = "admin"\n'
                'visibility = "public"\n'
                '[[menu]]\n'
                'label = "Visualizations"\n'
                'preset = "visualizations"\n'
                '[server]\n'
                'project_dir = "/var/www/toml.example.com"\n',
                encoding='utf-8',
            )

            _, deps, errors = validate_data_dir(data_dir)
            self.assertEqual(errors, [])
            self.assertEqual(len(deps), 1)
            self.assertEqual(deps[0].slug, 'tomltest')
            self.assertEqual(deps[0].server.host, '198.51.100.5')

            # Unknown key raises clear ConfigValidationError
            bad_cfg = dep_dir / 'bad.yaml'
            bad_cfg.write_text('domain: x.example.com\ntitle: X\ntypo_key: 123\n', encoding='utf-8')
            with self.assertRaises(ConfigValidationError) as ctx:
                load_deployment_config(bad_cfg, data_dir=data_dir)
            self.assertIn('typo_key', str(ctx.exception))

            # Conflicting deployment.yaml + deployment.toml in same dir fails validation
            (dep_dir / 'deployment.yaml').write_text('domain: x.example.com\ntitle: X\n', encoding='utf-8')
            _, _, conflict_errors = validate_data_dir(data_dir)
            self.assertTrue(any('Multiple deployment config files' in e for e in conflict_errors))

    def test_scaffold_formats_and_demo_data_validation(self):
        import tempfile
        from django.conf import settings
        from trees.deployments import discover_deployments, scaffold_deployment
        from trees.config_loader import validate_data_dir

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for fmt, slug in (('yaml', 'siteyaml'), ('toml', 'sitetoml'), ('py', 'sitepy')):
                dep_dir = scaffold_deployment(
                    root,
                    slug=slug,
                    domain=f'{slug}.example.com',
                    title=f'Title {slug}',
                    config_format=fmt,
                )
                self.assertTrue((dep_dir / f'deployment.{fmt}').is_file())
            discovered = discover_deployments(data_dir=root)
            self.assertEqual(sorted(discovered.keys()), ['sitepy', 'sitetoml', 'siteyaml'])

        # Built-in open-source demo dataset must always validate cleanly
        demo_dir = Path(settings.BASE_DIR) / 'examples' / 'demo_data'
        self.assertTrue(demo_dir.is_dir())
        _, demo_deps, demo_errors = validate_data_dir(demo_dir)
        self.assertEqual(demo_errors, [])
        self.assertEqual([d.slug for d in demo_deps], ['demo'])

    def test_zero_env_startup_and_production_secret_guard(self):
        import os
        import subprocess
        import sys
        from django.conf import settings

        manage_py = str(Path(settings.BASE_DIR) / 'manage.py')
        # Running with a nonexistent env file and PRODUCTION=0 must succeed cleanly
        dev_env = {
            'PATH': os.environ.get('PATH', ''),
            'TREEHOSTER_ENV_FILE': '/tmp/nonexistent_treehoster_test_env_file.env',
        }
        res_ok = subprocess.run(
            [sys.executable, manage_py, 'check'],
            env=dev_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_ok.returncode, 0, msg=res_ok.stderr)

        # Running with PRODUCTION=1 and placeholder/missing secret key must fail loudly
        prod_env = dict(dev_env)
        prod_env['PRODUCTION'] = '1'
        prod_env['DJANGO_SECRET_KEY'] = 'replace-with-a-random-secret-key'
        res_fail = subprocess.run(
            [sys.executable, manage_py, 'check'],
            env=prod_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(res_fail.returncode, 0)
        self.assertIn('DJANGO_SECRET_KEY', res_fail.stderr)

    def test_people_index_tree_dropdown_and_ordering(self):
        from django.test import Client
        from trees.content import render_page_html

        User = get_user_model()
        owner = User.objects.create_user(username='idx_owner', password='pw')
        tree = Tree.objects.create(owner=owner, name='Order Test Tree', slug='order-test', visibility=Visibility.PUBLIC)
        male = Gender.objects.get(code='male')
        female = Gender.objects.get(code='female')

        p_alpha = Person.objects.create(
            tree=tree, gender=female, given_name='Anna', family_name='Äberth',
            year_range='1880-1950', birth_date=datetime.date(1880, 3, 1), visibility=Visibility.PUBLIC,
        )
        p_zeta = Person.objects.create(
            tree=tree, gender=male, given_name='Zacharias', family_name='Zeller',
            year_range='1820-1890', birth_date=datetime.date(1820, 5, 10), visibility=Visibility.PUBLIC,
        )
        p_priv = Person.objects.create(
            tree=tree, gender=male, given_name='Secret', family_name='Hidden',
            year_range='1990-', birth_date=datetime.date(1990, 1, 1), visibility=Visibility.PRIVATE,
        )
        place_hd = Place.objects.create(tree=tree, name='Heidelberg, Baden, Germany', locality='Heidelberg')
        Event.objects.create(
            tree=tree,
            person=p_alpha,
            event_type=EventType.objects.get(code='birth'),
            place=place_hd,
            location='Heidelberg, Baden, Germany',
            date=datetime.date(1880, 3, 1),
        )

        website = Website.get_active()
        website.primary_tree = tree
        website.save()
        MenuItem.objects.filter(website=website).delete()

        client = Client()
        # 1. Default navbar puts Tree dropdown before Visualizations with exact child order
        detail_resp = client.get(tree.get_absolute_url())
        self.assertEqual(detail_resp.status_code, 200)
        detail_html = detail_resp.content.decode('utf-8')
        nav_html = detail_html.split('<nav', 1)[1].split('</nav>', 1)[0]
        tree_pos = nav_html.find('>Tree<') if '>Tree<' in nav_html else nav_html.find('Tree\n')
        viz_pos = nav_html.find('Visualizations')
        self.assertNotEqual(tree_pos, -1)
        self.assertNotEqual(viz_pos, -1)
        self.assertLess(tree_pos, viz_pos)

        # Check dropdown children order inside nav
        last = -1
        for child_lbl in ('Info', 'People', 'Tags', 'Places', 'Citations', 'Sources'):
            idx = nav_html.find(child_lbl)
            self.assertNotEqual(idx, -1, f'Missing Tree dropdown item {child_lbl}')
            self.assertGreater(idx, last, f'Tree dropdown item {child_lbl} out of order')
            last = idx

        # Check Visualizations dropdown children order (most standard -> most novel)
        from trees.config_loader import VISUALIZATIONS_MENU_PRESET
        expected_viz_order = (
            'Fan Chart',
            'Hourglass Chart',
            'Descendant Tree',
            'Ancestor Map',
            'Lifespan Timeline',
            'Pedigree Completeness',
            'Evidence Heatmap',
            'Origin Flow',
            'Village Network',
            'Family Constellation',
            'Time Machine',
            'Lineage Stripes',
        )
        self.assertEqual(tuple(spec.label for spec in VISUALIZATIONS_MENU_PRESET), expected_viz_order)
        last = -1
        for viz_lbl in expected_viz_order:
            idx = nav_html.find(viz_lbl)
            self.assertNotEqual(idx, -1, f'Missing Visualizations dropdown item {viz_lbl}')
            self.assertGreater(idx, last, f'Visualizations dropdown item {viz_lbl} out of order')
            last = idx

        # 2. Tree Detail stat cards in preferred order: People, Tags, Places, Citations, Sources, Search
        grid_html = detail_html.split('th-tree-explore-grid', 1)[1].split('</section>', 1)[0]
        last = -1
        for card_lbl in ('All People', 'All Tags', 'All Places', 'All Citations', 'All Sources', 'Search'):
            idx = grid_html.find(card_lbl)
            self.assertNotEqual(idx, -1, f'Missing Tree Detail card {card_lbl}')
            self.assertGreater(idx, last, f'Tree Detail card {card_lbl} out of order')
            last = idx

        # 3. People index page: 200, redacts private, shows birth place, A-Z filter handles accented Ä -> A, sort works
        people_url = tree.get_people_url()
        resp = client.get(people_url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('Anna Äberth', html)
        self.assertIn('Zacharias Zeller', html)
        self.assertIn('Heidelberg', html)
        self.assertNotIn('Secret Hidden', html)
        self.assertNotIn('style="', html)

        # Letter filter A matches accented Äberth and excludes Zeller
        resp_a = client.get(f'{people_url}?letter=A')
        html_a = resp_a.content.decode('utf-8')
        self.assertIn('Anna Äberth', html_a)
        self.assertNotIn('Zacharias Zeller', html_a)

        # Sort by oldest birth year puts 1820 Zeller before 1880 Äberth
        resp_birth = client.get(f'{people_url}?sort=birth_asc')
        html_birth = resp_birth.content.decode('utf-8')
        self.assertLess(html_birth.find('Zacharias Zeller'), html_birth.find('Anna Äberth'))

        # Quick text filter
        resp_q = client.get(f'{people_url}?q=Zeller')
        html_q = resp_q.content.decode('utf-8')
        self.assertIn('Zacharias Zeller', html_q)
        self.assertNotIn('Anna Äberth', html_q)

        # Owner sees private person
        client.force_login(owner)
        resp_owner = client.get(people_url)
        self.assertIn('Secret Hidden', resp_owner.content.decode('utf-8'))

        # Shortcodes [[people]] and [[places]]
        rendered = render_page_html(
            '<a href="[[people]]">P</a> <a href="[[places]]">L</a>',
            user=owner,
            website=website,
            tree=tree,
        )
        self.assertIn(tree.get_people_url(), rendered)
        self.assertIn(tree.get_places_url(), rendered)

    def test_deep_ancestor_relation_table_is_linear_not_exponential(self):
        from django.test import Client
        from trees.models import Family, FamilyMembership, RelationshipType, Role
        from trees.templatetags.trees_extras import _build_pruned_path_rows

        User = get_user_model()
        owner = User.objects.create_user(username='deep_owner', password='pw')
        tree = Tree.objects.create(owner=owner, name='Deep Line Tree', slug='deep-line', visibility=Visibility.PUBLIC)
        male = Gender.objects.get(code='male')
        female = Gender.objects.get(code='female')
        role_child = Role.objects.get(code='child')
        role_father = Role.objects.get(code='father')
        role_mother = Role.objects.get(code='mother')
        rel_bio = RelationshipType.objects.get(code='biological')

        # Build a 20-generation alternating paternal/maternal ancestor chain (2^20 = 1,048,576 dense rows)
        depth = 20
        people = []
        for gen in range(depth + 1):
            g = male if gen % 2 == 0 else female
            p = Person.objects.create(
                tree=tree,
                gender=g,
                given_name=f'Gen{gen}',
                family_name='DeepLine',
                year_range=f'{2000 - gen * 25}-?',
                visibility=Visibility.PUBLIC,
            )
            people.append(p)
        for gen in range(depth):
            fam = Family.objects.create(tree=tree)
            FamilyMembership.objects.create(family=fam, person=people[gen], role=role_child, relationship_type=rel_bio)
            parent = people[gen + 1]
            parent_role = role_father if parent.gender_code == 'male' else role_mother
            FamilyMembership.objects.create(family=fam, person=parent, role=parent_role, relationship_type=rel_bio)
        # Ensure the root ancestor also has a child membership so the CTE includes them
        top_fam = Family.objects.create(tree=tree)
        FamilyMembership.objects.create(family=top_fam, person=people[-1], role=role_child, relationship_type=rel_bio)

        client = Client()
        url = reverse('trees:person.relation', args=[tree.slug, people[0].id, people[-1].id])
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('Gen0', html)
        self.assertIn(f'Gen{depth}', html)
        # Total <tr> tags must be O(depth), nowhere near 2**depth
        self.assertLess(html.count('<tr'), 80)

        # Verify exact rectangular geometry of pruned rows (every row sums to depth + 1 columns)
        span = people[0].get_tree_span_to(people[-1])
        self.assertEqual(span.lhs_mrca.level, depth)
        pruned_rows = _build_pruned_path_rows({m.index: m for m in span.path_from_mrca_to_lhs}, depth)
        self.assertEqual(len(pruned_rows), depth + 1)
        active_rowspans = [0] * (depth + 1)
        for row in pruned_rows:
            occupied = sum(1 for r in active_rowspans if r > 0)
            added_cols = sum(cell.colspan for cell in row['memberships'])
            self.assertEqual(occupied + added_cols, depth + 1)
            col = 0
            for cell in row['memberships']:
                while active_rowspans[col] > 0:
                    col += 1
                for c in range(col, col + cell.colspan):
                    active_rowspans[c] = cell.rowspan
                col += cell.colspan
            active_rowspans = [max(0, r - 1) for r in active_rowspans]
        self.assertEqual(active_rowspans, [0] * (depth + 1))

    def test_novel_group_c_visualizations_and_stripes_embed(self):
        import json
        import re
        from django.test import Client
        from trees.content import render_page_html
        from trees.models import Family, FamilyMembership, RelationshipType, Role

        User = get_user_model()
        owner = User.objects.create_user(username='nov_owner', password='pw')
        tree = Tree.objects.create(owner=owner, name='Novel Viz Tree', slug='novel-viz', visibility=Visibility.PUBLIC)
        male = Gender.objects.get(code='male')
        female = Gender.objects.get(code='female')

        root = Person.objects.create(
            tree=tree, gender=female, given_name='Clara', family_name='Aldridge',
            atid='@I10@', year_range='1904-1986',
            birth_date=datetime.date(1904, 4, 1), death_date=datetime.date(1986, 8, 12),
            visibility=Visibility.PUBLIC,
        )
        father = Person.objects.create(
            tree=tree, gender=male, given_name='Thomas', family_name='Aldridge',
            atid='@I11@', year_range='1874-1951',
            birth_date=datetime.date(1874, 2, 14), death_date=datetime.date(1951, 11, 3),
            visibility=Visibility.PUBLIC,
        )
        mother = Person.objects.create(
            tree=tree, gender=female, given_name='Marie', family_name='Vogel',
            atid='@I12@', year_range='1876-1960',
            birth_date=datetime.date(1876, 6, 9), death_date=datetime.date(1960, 1, 20),
            visibility=Visibility.PUBLIC,
        )
        hidden = Person.objects.create(
            tree=tree, gender=male, given_name='Hidden', family_name='Relative',
            atid='@I13@', year_range='1992-',
            birth_date=datetime.date(1992, 5, 1),
            visibility=Visibility.PRIVATE,
        )
        tree.root_person = root
        tree.save()

        fam = Family.objects.create(tree=tree)
        rel_bio = RelationshipType.objects.get(code='biological')
        FamilyMembership.objects.create(family=fam, person=root, role=Role.objects.get(code='child'), relationship_type=rel_bio)
        FamilyMembership.objects.create(family=fam, person=father, role=Role.objects.get(code='father'), relationship_type=rel_bio)
        FamilyMembership.objects.create(family=fam, person=mother, role=Role.objects.get(code='mother'), relationship_type=rel_bio)

        Event.objects.create(
            tree=tree, person=father, event_type=EventType.objects.get(code='birth'),
            date=datetime.date(1874, 2, 14), location='York, Yorkshire, England',
        )
        Event.objects.create(
            tree=tree, family=fam, event_type=EventType.objects.get(code='marriage'),
            date=datetime.date(1900, 5, 12), location='Columbus, Ohio, USA',
        )

        website = Website.get_active()
        website.primary_tree = tree
        website.save()

        client = Client()

        def _extract_json(resp, script_id):
            html = resp.content.decode('utf-8')
            m = re.search(rf'<script id="{re.escape(script_id)}" type="application/json">(.*?)</script>', html, re.S)
            self.assertIsNotNone(m, f'Missing json_script {script_id}')
            return json.loads(m.group(1))

        # 1. All 6 HTML routes return 200, valid JSON, zero inline style=, and redact private person
        html_checks = [
            (tree.get_time_machine_url(), 'time-machine-data'),
            (root.get_time_machine_url(), 'time-machine-data'),
            (tree.get_stripes_url(), 'stripes-chart-data'),
            (root.get_stripes_url(), 'stripes-chart-data'),
            (tree.get_constellation_url(), 'constellation-chart-data'),
            (root.get_constellation_url(), 'constellation-chart-data'),
        ]
        for url, script_id in html_checks:
            resp = client.get(url)
            self.assertEqual(resp.status_code, 200, f'Expected 200 for {url}')
            html = resp.content.decode('utf-8')
            self.assertNotIn('style="', html, f'Inline style attr found in {url}')
            self.assertNotIn('Hidden Relative', html, f'Private person leaked in {url}')
            payload = _extract_json(resp, script_id)
            self.assertEqual(payload['tree']['slug'], tree.slug)

        # 2. Verify payload details for each visualization
        tm_payload = _extract_json(client.get(tree.get_time_machine_url()), 'time-machine-data')
        self.assertEqual(len(tm_payload['people']), 3)
        self.assertLessEqual(tm_payload['range']['min_year'], 1874)

        st_json_resp = client.get(reverse('trees:tree.stripes_data', args=[tree.slug]))
        self.assertEqual(st_json_resp.status_code, 200)
        st_payload = st_json_resp.json()
        self.assertIn('1', st_payload['slots'])
        self.assertIn('2', st_payload['slots'])
        self.assertIn('3', st_payload['slots'])
        self.assertEqual(st_payload['slots']['2']['town'], 'York')

        st_person_resp = client.get(reverse('trees:person.stripes_data', args=[tree.slug, root.id]))
        self.assertEqual(st_person_resp.status_code, 200)

        con_payload = _extract_json(client.get(tree.get_constellation_url()), 'constellation-chart-data')
        self.assertEqual(len(con_payload['nodes']), 3)
        self.assertGreaterEqual(len(con_payload['edges']), 2)
        self.assertEqual(con_payload['default_scope'], 'all')

        # 3. Shortcodes [[stripes:...]], [[time_machine]], [[constellation]] survive nh3 sanitization
        rendered = render_page_html(
            '[[stripes:color=village,gens=5,compact=1,person=@I10@|Origin Tapestry]] '
            '<a href="[[time_machine]]">TM</a> <a href="[[constellation]]">C</a>',
            user=None,
            website=website,
            tree=tree,
        )
        self.assertIn('data-th-stripes-url="', rendered)
        self.assertIn('data-th-stripes-color="village"', rendered)
        self.assertIn('data-th-stripes-gens="5"', rendered)
        self.assertIn('data-th-stripes-compact="1"', rendered)
        self.assertIn('Origin Tapestry', rendered)
        self.assertIn(tree.get_time_machine_url(), rendered)
        self.assertIn(tree.get_constellation_url(), rendered)

        # 4. Private tree blocks anonymous access on all endpoints and suppresses [[stripes]]
        tree.visibility = Visibility.PRIVATE
        tree.save()
        for url in (
            tree.get_time_machine_url(),
            tree.get_stripes_url(),
            reverse('trees:tree.stripes_data', args=[tree.slug]),
            tree.get_constellation_url(),
        ):
            r = client.get(url)
            self.assertIn(r.status_code, (302, 403, 404), f'Expected private block for {url}')
        self.assertEqual(
            render_page_html('[[stripes]]', user=None, website=website, tree=tree).strip(),
            '',
        )

        # Owner sees private person in constellation & time machine
        client.force_login(owner)
        tm_owner = _extract_json(client.get(tree.get_time_machine_url()), 'time-machine-data')
        self.assertEqual(len(tm_owner['people']), 4)

        # 5. Unified Ahnentafel card renders identically on Tree Detail and Person Ahnentafel pages
        tree.visibility = Visibility.PUBLIC
        tree.save()
        # Ancestor CTE only walks parents that also have their own `child` membership
        for parent in (father, mother):
            FamilyMembership.objects.create(
                family=Family.objects.create(tree=tree), person=parent,
                role=Role.objects.get(code='child'), relationship_type=rel_bio,
            )
        anon = Client()
        for url, expect_full_link in ((tree.get_absolute_url(), True), (root.get_tafel_url(), False)):
            html = anon.get(url).content.decode('utf-8')
            self.assertIn('th-tafel-embed-card th-tafel-embed-wide', html, url)
            self.assertIn('Gen 1 \u00b7 Parents', html, url)
            self.assertIn('<strong>2</strong> ancestors', html, url)
            self.assertIn('<strong>1</strong> generation<', html, url)
            self.assertIn('th-tafel-embed-row father-side', html, url)
            self.assertIn('th-tafel-embed-row mother-side', html, url)
            self.assertIn('<span class="th-tafel-embed-surname">Aldridge</span>', html, url)
            self.assertNotIn('th-tafel-table', html, url)
            self.assertNotIn('Hidden Relative', html, url)
            self.assertEqual(f'href="{root.get_tafel_url()}"' in html.split('th-tafel-embed-card', 1)[1], expect_full_link, url)















