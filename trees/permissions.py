from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import Http404

from trees.models import TreeAccess, Visibility


def find_user(username: str):
    """Case-insensitive user lookup raising Http404 if not found."""
    User = get_user_model()
    try:
        return User.objects.get(username__iexact=username)
    except User.DoesNotExist:
        raise Http404


def _is_authenticated_active(user):
    return bool(user and getattr(user, 'is_authenticated', False) and getattr(user, 'is_active', True))


def get_tree_access(user, tree):
    """Return the TreeAccess grant for (user, tree), or None."""
    if not tree or not _is_authenticated_active(user):
        return None
    if tree.owner_id == user.id:
        return None
    return TreeAccess.objects.select_related('role').filter(
        tree_id=tree.id,
        user_id=user.id,
    ).first()


def get_tree_role(user, tree):
    """Return 'owner', 'editor', 'viewer', or None for the user on this tree."""
    if not tree or not _is_authenticated_active(user):
        return None
    if tree.owner_id == user.id:
        return 'owner'
    access = get_tree_access(user, tree)
    return access.role_code if access else None


def can_manage_tree(user, tree):
    """Only the tree owner can edit tree settings, manage sharing, or delete the tree."""
    return bool(tree and _is_authenticated_active(user) and tree.owner_id == user.id)


def can_edit_tree(user, tree):
    """Owner or users granted the 'editor' role can edit tree content."""
    if not tree or not _is_authenticated_active(user):
        return False
    if tree.owner_id == user.id:
        return True
    return TreeAccess.objects.filter(
        tree_id=tree.id,
        user_id=user.id,
        role_code='editor',
    ).exists()


def can_view_tree(user, tree):
    """Owner, any shared user (viewer/editor), or anyone if tree is public/unlisted."""
    if not tree:
        return False
    if _is_authenticated_active(user):
        if tree.owner_id == user.id:
            return True
        if TreeAccess.objects.filter(tree_id=tree.id, user_id=user.id).exists():
            return True
    return tree.visibility != Visibility.PRIVATE


def can_view_private_people(user, tree):
    """Owner, editors, and invited viewers with can_view_private=True can view private/living people."""
    if not tree or not _is_authenticated_active(user):
        return False
    if tree.owner_id == user.id:
        return True
    return TreeAccess.objects.filter(
        tree_id=tree.id,
        user_id=user.id,
    ).filter(
        Q(role_code='editor') | Q(can_view_private=True)
    ).exists()


def get_tree_access_context(user, tree):
    """Compute template/view access flags with at most one indexed query."""
    if not tree or not _is_authenticated_active(user):
        return {
            'is_owner': False,
            'can_edit': False,
            'can_view_private': False,
            'tree_role': None,
        }
    if tree.owner_id == user.id:
        return {
            'is_owner': True,
            'can_edit': True,
            'can_view_private': True,
            'tree_role': 'owner',
        }
    access = get_tree_access(user, tree)
    if not access:
        return {
            'is_owner': False,
            'can_edit': False,
            'can_view_private': False,
            'tree_role': None,
        }
    is_editor = (access.role_code == 'editor')
    return {
        'is_owner': False,
        'can_edit': is_editor,
        'can_view_private': is_editor or bool(access.can_view_private),
        'tree_role': access.role_code,
    }


def _shared_tree_ids_subquery(user, role_code=None, private_people_only=False):
    qs = TreeAccess.objects.filter(user_id=user.id)
    if role_code is not None:
        qs = qs.filter(role_code=role_code)
    if private_people_only:
        qs = qs.filter(Q(role_code='editor') | Q(can_view_private=True))
    return qs.values('tree_id')


def tree_owner_q(user, prefix=''):
    if not _is_authenticated_active(user):
        return Q(pk__in=[])
    return Q(**{f'{prefix}owner_id': user.id})


def tree_edit_q(user, prefix=''):
    if not _is_authenticated_active(user):
        return Q(pk__in=[])
    return (
        Q(**{f'{prefix}owner_id': user.id})
        | Q(**{f'{prefix}id__in': _shared_tree_ids_subquery(user, role_code='editor')})
    )


def tree_view_q(user, prefix=''):
    public_q = ~Q(**{f'{prefix}visibility': Visibility.PRIVATE})
    if not _is_authenticated_active(user):
        return public_q
    return (
        Q(**{f'{prefix}owner_id': user.id})
        | Q(**{f'{prefix}id__in': _shared_tree_ids_subquery(user)})
        | public_q
    )


def tree_access_q(user, access='view', prefix=''):
    if access == 'owner':
        return tree_owner_q(user, prefix=prefix)
    if access == 'edit':
        return tree_edit_q(user, prefix=prefix)
    return tree_view_q(user, prefix=prefix)


def person_access_q(user, access='view', person_prefix='', tree_prefix='tree__', nullable_person=False):
    """Build a single-query Q filter enforcing both tree access and private-person visibility."""
    if access == 'owner':
        return tree_owner_q(user, prefix=tree_prefix)
    if access == 'edit':
        return tree_edit_q(user, prefix=tree_prefix)

    non_private_person = ~Q(**{f'{person_prefix}visibility': Visibility.PRIVATE})
    if nullable_person:
        person_field = person_prefix[:-2] if person_prefix.endswith('__') else person_prefix
        non_private_person = Q(**{f'{person_field}__isnull': True}) | non_private_person

    public_tree_q = ~Q(**{f'{tree_prefix}visibility': Visibility.PRIVATE})
    if not _is_authenticated_active(user):
        return public_tree_q & non_private_person

    can_see_private_tree = (
        Q(**{f'{tree_prefix}owner_id': user.id})
        | Q(**{f'{tree_prefix}id__in': _shared_tree_ids_subquery(user, private_people_only=True)})
    )
    can_see_public_only_tree = (
        Q(**{f'{tree_prefix}id__in': _shared_tree_ids_subquery(user)})
        | public_tree_q
    )
    return can_see_private_tree | (can_see_public_only_tree & non_private_person)


def person_visibility_q(user, tree, prefix='', nullable_person=False):
    """For queries already scoped to a verified tree, hide private people when needed."""
    if can_view_private_people(user, tree):
        return Q()
    non_private = ~Q(**{f'{prefix}visibility': Visibility.PRIVATE})
    if nullable_person:
        person_field = prefix[:-2] if prefix.endswith('__') else prefix
        return Q(**{f'{person_field}__isnull': True}) | non_private
    return non_private


def can_manage_site(user, website=None):
    """Site admins (staff/superuser) or the owner of the website's primary tree."""
    if not _is_authenticated_active(user):
        return False
    if user.is_staff or user.is_superuser:
        return True
    if website and website.primary_tree_id and website.primary_tree.owner_id == user.id:
        return True
    return False


def can_view_page(user, page, website=None):
    """Public/unlisted pages are viewable by anyone; private pages require site admin or tree private access."""
    if not page:
        return False
    if page.visibility != Visibility.PRIVATE:
        return True
    site = website or getattr(page, 'website', None)
    if can_manage_site(user, site):
        return True
    if page.tree_id and can_view_private_people(user, page.tree):
        return True
    return False
