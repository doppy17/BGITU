"""Тесты нескольких ролей у профиля и роли «Гость».

Проверяем обратную совместимость: старое поле ``Profile.role`` остаётся
основной ролью, а ``roles`` добавляет дополнительные. Права объединяются:
``role_can`` истинно, если право есть у любой роли.
"""
import importlib
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.urls import reverse

from apps.education.models import Group, Grade

from .models import Contact, Profile, ProfileHistory, Role
from .permissions import get_role, get_roles, role_can


def make_role(code, name, **flags):
    return Role.objects.create(code=code, name=name, **flags)


class MultiRoleModelTests(TestCase):
    """M2M ``roles`` и свойства ``all_roles`` / ``primary_role``."""

    @classmethod
    def setUpTestData(cls):
        cls.student_role = make_role('student', 'Студент', can_upload_works=True)
        cls.monitor_role = make_role('monitor', 'Староста группы', can_grade=True)
        cls.guest_role = make_role('guest', 'Гость', can_upload_works=False)
        cls.teacher_role = make_role('teacher', 'Преподаватель', can_create_courses=True)

    def make_user(self, username, role=None):
        user = User.objects.create_user(username, password='demo12345')
        profile = user.profile
        profile.role = role
        profile.save(update_fields=['role'])
        return user

    def test_all_roles_falls_back_to_single_legacy_role(self):
        user = self.make_user('role-single', self.student_role)
        self.assertEqual(user.profile.all_roles, [self.student_role])
        self.assertEqual(user.profile.primary_role, self.student_role)

    def test_all_roles_returns_every_m2m_role(self):
        user = self.make_user('role-multi', self.student_role)
        user.profile.roles.set([self.student_role, self.monitor_role])
        self.assertEqual(
            {role.pk for role in user.profile.all_roles},
            {self.student_role.pk, self.monitor_role.pk},
        )
        self.assertEqual(user.profile.primary_role, self.student_role)

    def test_primary_role_is_first_m2m_when_legacy_role_empty(self):
        user = self.make_user('role-only-m2m')
        user.profile.roles.set([self.monitor_role, self.guest_role])
        self.assertEqual(user.profile.primary_role, self.monitor_role)
        self.assertEqual(
            {role.pk for role in user.profile.all_roles},
            {self.monitor_role.pk, self.guest_role.pk},
        )

    def test_legacy_role_is_kept_in_all_roles_even_if_not_duplicated(self):
        user = self.make_user('role-not-in-m2m', self.student_role)
        user.profile.roles.set([self.teacher_role])
        self.assertEqual(
            {role.pk for role in user.profile.all_roles},
            {self.student_role.pk, self.teacher_role.pk},
        )
        self.assertEqual(user.profile.primary_role, self.student_role)

    def test_no_roles_gives_empty_list_and_none(self):
        user = self.make_user('role-none')
        self.assertEqual(user.profile.all_roles, [])
        self.assertIsNone(user.profile.primary_role)


class MultiRolePermissionTests(TestCase):
    """Права объединяются по всем ролям, старые одиночные роли работают."""

    @classmethod
    def setUpTestData(cls):
        cls.student_role = make_role('student', 'Студент', can_upload_works=True)
        cls.monitor_role = make_role('monitor', 'Староста группы', can_grade=True, can_upload_works=False)
        cls.dean_role = make_role('dean', 'Деканат', can_manage_users=True, can_upload_works=False)
        cls.guest_role = make_role('guest', 'Гость', can_upload_works=False)
        cls.dev_role = make_role('developer', 'Разработчик', is_developer=True)

    def make_user(self, username, role=None):
        user = User.objects.create_user(username, password='demo12345')
        profile = user.profile
        profile.role = role
        profile.save(update_fields=['role'])
        return user

    def test_role_can_true_when_any_role_grants(self):
        user = self.make_user('perm-multi', self.guest_role)
        user.profile.roles.set([self.guest_role, self.monitor_role])
        self.assertTrue(role_can(user, 'can_grade'))
        self.assertFalse(role_can(user, 'can_manage_users'))
        self.assertFalse(role_can(user, 'can_upload_works'))

    def test_role_can_uses_every_role_union(self):
        user = self.make_user('perm-union', self.student_role)
        user.profile.roles.set([self.student_role, self.dean_role])
        self.assertTrue(role_can(user, 'can_upload_works'))     # студент
        self.assertTrue(role_can(user, 'can_manage_users'))     # деканат

    def test_get_roles_and_get_role(self):
        user = self.make_user('perm-roles', self.guest_role)
        user.profile.roles.set([self.guest_role, self.monitor_role])
        self.assertEqual(
            {role.pk for role in get_roles(user)},
            {self.guest_role.pk, self.monitor_role.pk},
        )
        self.assertEqual(get_role(user), self.guest_role)

    def test_get_roles_falls_back_to_legacy_role(self):
        user = self.make_user('perm-legacy', self.student_role)
        self.assertEqual(get_roles(user), [self.student_role])
        self.assertEqual(get_role(user), self.student_role)

    def test_developer_flag_in_any_role_opens_everything(self):
        user = self.make_user('perm-dev', self.guest_role)
        user.profile.roles.set([self.guest_role, self.dev_role])
        self.assertTrue(role_can(user, 'can_manage_roles'))
        self.assertTrue(role_can(user, 'can_manage_schedule'))

    def test_superuser_and_anonymous(self):
        user = self.make_user('perm-super', self.guest_role)
        user.is_superuser = True
        user.save(update_fields=['is_superuser'])
        self.assertTrue(role_can(user, 'can_manage_users'))
        self.assertFalse(role_can(SimpleNamespace(is_authenticated=False), 'can_grade'))
        self.assertEqual(get_roles(SimpleNamespace(is_authenticated=False)), [])
        self.assertIsNone(get_role(SimpleNamespace(is_authenticated=False)))

    def test_guest_role_has_no_upload(self):
        guest = self.make_user('perm-guest', self.guest_role)
        self.assertFalse(role_can(guest, 'can_upload_works'))
        self.assertFalse(role_can(guest, 'can_grade'))
        self.assertFalse(role_can(guest, 'can_manage_users'))


class GuestProfileViewTests(TestCase):
    """Гость видит только ФИО, роли и контакты; студенческие блоки скрыты."""

    @classmethod
    def setUpTestData(cls):
        cls.student_role = make_role('student', 'Студент', can_upload_works=True)
        cls.monitor_role = make_role('monitor', 'Староста группы', can_grade=True)
        cls.guest_role = make_role('guest', 'Гость', can_upload_works=False)
        cls.group = Group.objects.create(
            code='ИСТ-201', course=2, program='09.03.02 Информационные системы и технологии',
            institute='Инженерно-экономический институт',
        )

        cls.guest = User.objects.create_user(
            'guest-view', password='demo12345', first_name='Елена', last_name='Гостева',
        )
        cls.guest.profile.role = cls.guest_role
        cls.guest.profile.roles.set([cls.guest_role])
        cls.guest.profile.save(update_fields=['role'])
        Contact.objects.create(user=cls.guest, kind=Contact.KIND_PHONE, value='+7 900 000-00-00', is_primary=True)

        cls.student = User.objects.create_user(
            'student-view', password='demo12345', first_name='Георгий', last_name='Портнов',
        )
        cls.student.profile.role = cls.student_role
        cls.student.profile.roles.set([cls.student_role])
        cls.student.profile.group = cls.group
        cls.student.profile.save(update_fields=['role', 'group'])

    def test_guest_context_flags(self):
        self.client.force_login(self.guest)
        response = self.client.get(reverse('portal:profile'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['is_guest'])
        self.assertEqual([role.pk for role in response.context['roles']], [self.guest_role.pk])

    def test_guest_sees_only_profile_and_contacts(self):
        self.client.force_login(self.guest)
        response = self.client.get(reverse('portal:profile'))
        html = response.content.decode()
        self.assertIn('Гостева', html)
        self.assertIn('Гость', html)
        self.assertIn('Контакты', html)
        self.assertIn('+7 900 000-00-00', html)
        self.assertIn('Выйти из учётной записи', html)
        # Студенческие блоки скрыты.
        self.assertNotIn('Студенческий билет', html)
        self.assertNotIn('Успеваемость и рейтинг', html)
        self.assertNotIn('История перемещений', html)
        self.assertNotIn('Инженерно-экономический институт', html)

    def test_student_keeps_student_blocks(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse('portal:profile'))
        self.assertFalse(response.context['is_guest'])
        html = response.content.decode()
        self.assertIn('Студенческий билет', html)
        self.assertIn('Успеваемость и рейтинг', html)
        self.assertIn('История перемещений', html)

    def test_guest_with_student_role_is_not_guest(self):
        self.student.profile.roles.add(self.guest_role)
        self.client.force_login(self.student)
        response = self.client.get(reverse('portal:profile'))
        self.assertFalse(response.context['is_guest'])
        self.assertIn('Студенческий билет', response.content.decode())

    def test_all_roles_are_shown_as_badges(self):
        user = User.objects.create_user('multi-view', password='demo12345')
        user.profile.role = self.student_role
        user.profile.roles.set([self.student_role, self.monitor_role])
        user.profile.save(update_fields=['role'])
        self.client.force_login(user)
        response = self.client.get(reverse('portal:profile'))
        html = response.content.decode()
        self.assertIn('Студент', html)
        self.assertIn('Староста группы', html)
        self.assertEqual(html.count('badge badge--accent'), 2)


class ProfileRolesMigrationTests(TestCase):
    """RunPython миграции переносит старую role в roles и идемпотентен."""

    def test_copy_role_to_roles(self):
        migration = importlib.import_module('apps.accounts.migrations.0012_profile_roles')
        role = make_role('migration-role', 'Роль миграции')
        user = User.objects.create_user('migration-user', password='demo12345')
        profile = user.profile
        profile.role = role
        profile.save(update_fields=['role'])
        profile.roles.clear()

        editor = SimpleNamespace(connection=connection)
        migration.copy_role_to_roles(django_apps, editor)
        migration.copy_role_to_roles(django_apps, editor)  # идемпотентно

        self.assertEqual(list(profile.roles.values_list('pk', flat=True)), [role.pk])
        self.assertEqual(profile.roles.count(), 1)


class SeedDemoGuestTests(TestCase):
    """seed_demo создаёт гостя и синхронизирует roles из role."""

    def run_seed(self):
        # Расписание в тестах ролей не нужно — не тратим время на xls.
        with patch('apps.accounts.management.commands.seed_demo.Command.make_schedule'):
            call_command('seed_demo', verbosity=0)

    def test_seed_creates_guest_without_student_data(self):
        self.run_seed()
        guest = User.objects.get(username='guest')
        self.assertTrue(guest.check_password('demo12345'))
        profile = guest.profile
        self.assertEqual(profile.role.code, 'guest')
        self.assertIn('guest', {role.code for role in profile.roles.all()})
        self.assertIsNone(profile.group)
        self.assertEqual(profile.record_book, '')
        self.assertEqual(profile.ticket_number, '')
        self.assertIsNone(profile.enrollment_year)
        self.assertFalse(Grade.objects.filter(student=guest).exists())
        self.assertFalse(ProfileHistory.objects.filter(user=guest).exists())
        self.assertTrue(profile.is_guest_only)
        self.assertFalse(role_can(guest, 'can_upload_works'))

    def test_seed_syncs_roles_for_every_demo_profile(self):
        self.run_seed()
        for username in ('student', 'monitor', 'dean', 'teacher', 'admin', 'developer', 'guest'):
            profile = User.objects.get(username=username).profile
            self.assertIn(
                profile.role_id,
                set(profile.roles.values_list('pk', flat=True)),
                f'{username}: основная роль не попала в roles',
            )

    def test_seed_is_idempotent_for_roles(self):
        self.run_seed()
        self.run_seed()
        student = User.objects.get(username='student')
        self.assertEqual(student.profile.roles.count(), 1)
        self.assertEqual(Role.objects.filter(code='guest').count(), 1)

    def test_student_in_seed_has_student_role(self):
        self.run_seed()
        student = User.objects.get(username='student')
        self.assertTrue(role_can(student, 'can_upload_works'))
        self.assertFalse(student.profile.is_guest_only)
