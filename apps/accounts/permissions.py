"""Проверки прав по роли. developer и superuser проходят всё.

У профиля может быть несколько ролей (``Profile.roles``), но старое поле
``Profile.role`` остаётся основной ролью. Все проверки ниже работают с полным
набором ролей, поэтому 82 старых места с ``profile.role`` не ломаются:
``get_role`` по-прежнему возвращает одну основную роль.
"""
from functools import wraps

from django.core.exceptions import PermissionDenied


def get_roles(user):
    """Все роли пользователя; для старых профилей — ``[role]``."""
    if not getattr(user, 'is_authenticated', False):
        return []
    profile = getattr(user, 'profile', None)
    if not profile:
        return []
    roles = getattr(profile, 'all_roles', None)
    if roles is not None:
        return [role for role in roles if role is not None]
    # Профиль без новых свойств (заглушка/старый объект) — только одна роль.
    role = getattr(profile, 'role', None)
    return [role] if role else []


def get_role(user):
    """Основная роль пользователя — для старого кода и шаблонов."""
    if not getattr(user, 'is_authenticated', False):
        return None
    profile = getattr(user, 'profile', None)
    if not profile:
        return None
    primary = getattr(profile, 'primary_role', None)
    if primary is not None:
        return primary
    return getattr(profile, 'role', None)


def role_can(user, permission):
    """permission — имя булева поля Role, например can_grade.

    Достаточно, чтобы право было у любой роли пользователя (или у любой
    роли стоял ``is_developer``); superuser проходит всё.
    """
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    for role in get_roles(user):
        if getattr(role, 'is_developer', False):
            return True
        if getattr(role, permission, False):
            return True
    return False


def role_required(permission):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not role_can(request.user, permission):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
