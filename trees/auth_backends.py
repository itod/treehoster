from django.contrib.auth import get_user_model
from django.contrib.auth.backends import BaseBackend, ModelBackend

from trees.models import (
    Citation,
    CitationImage,
    Event,
    EventCitation,
    Family,
    FamilyMembership,
    Person,
    PersonCitation,
    Source,
    Tag,
    TagGroup,
    TagMembership,
    Transcription,
    Tree,
    TreeAccess,
    Visibility,
)
from trees.permissions import (
    can_edit_tree,
    can_manage_tree,
    can_view_private_people,
    can_view_tree,
)


def _resolve_tree(obj):
    if isinstance(obj, Tree):
        return obj
    if isinstance(obj, (Person, Family, Event, Source, Citation, Tag, TagGroup, TreeAccess)):
        return obj.tree
    if isinstance(obj, (Transcription, CitationImage)):
        return obj.citation.tree
    if isinstance(obj, EventCitation):
        return obj.event.tree
    if isinstance(obj, PersonCitation):
        return obj.person.tree
    if isinstance(obj, FamilyMembership):
        return obj.person.tree
    if isinstance(obj, TagMembership):
        return obj.tag.tree
    return None


class CaseInsensitiveModelBackend(ModelBackend):
    """Standard Django ModelBackend with case-insensitive username matching."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        UserModel = get_user_model()
        if username is None:
            username = kwargs.get(UserModel.USERNAME_FIELD)
        if username is None or password is None:
            return None
        try:
            user = UserModel._default_manager.get(**{f'{UserModel.USERNAME_FIELD}__iexact': username})
        except UserModel.DoesNotExist:
            UserModel().set_password(password)
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None


class TreePermissionBackend(BaseBackend):
    """Object-level permission backend integrating TreeAccess with Django's user.has_perm(perm, obj)."""

    def authenticate(self, request, **kwargs):
        return None

    def has_perm(self, user_obj, perm, obj=None):
        if obj is None or not user_obj or not user_obj.is_active:
            return False

        if '.' not in perm:
            return False
        app_label, codename = perm.split('.', 1)
        if app_label != 'trees':
            return False

        tree = _resolve_tree(obj)
        if tree is None:
            return False

        # Tree-level management permissions (owner-only)
        if codename in ('change_tree', 'delete_tree', 'add_treeaccess', 'change_treeaccess', 'delete_treeaccess'):
            return can_manage_tree(user_obj, tree)

        # View permissions
        if codename.startswith('view_'):
            if not can_view_tree(user_obj, tree):
                return False
            if isinstance(obj, Person) and obj.visibility == Visibility.PRIVATE:
                return can_view_private_people(user_obj, tree)
            if isinstance(obj, Event) and obj.person_id and obj.person and obj.person.visibility == Visibility.PRIVATE:
                return can_view_private_people(user_obj, tree)
            return True

        # Content add/change/delete permissions (owner or editor)
        if codename.startswith(('add_', 'change_', 'delete_')):
            return can_edit_tree(user_obj, tree)

        return False
