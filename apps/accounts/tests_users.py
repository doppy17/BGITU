"""Раздел «Пользователи»: список всех ролей, множественные фильтры, профиль."""
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.education.models import Group

from .models import Profile, Role


class UsersDirectoryTests(TestCase):
    def setUp(self):
        self.student_role = Role.objects.create(code='student', name='Студент', can_upload_works=True)
        self.teacher_role = Role.objects.create(code='teacher', name='Преподаватель', can_create_courses=True)
        self.dean_role = Role.objects.create(code='dean', name='Деканат', can_manage_users=True)
        self.dev_role = Role.objects.create(code='developer', name='Разработчик', is_developer=True)

        self.group_a = Group.objects.create(code='ИСТ-101', course=1, institute='Институт А')
        self.group_b = Group.objects.create(code='ЭК-201', course=2, institute='Институт Б')

        today = timezone.localdate()
        self.student_a = self.make_user(
            'student_a', 'Антонов', 'Антон', self.student_role, self.group_a,
            birth_date=date(today.year - 20, 1, 1), record_book='ИСТ-101/01',
            institute_override='',
        )
        self.student_b = self.make_user(
            'student_b', 'Борисов', 'Борис', self.student_role, self.group_b,
            birth_date=date(today.year - 30, 1, 1), record_book='ЭК-201/07',
            institute_override='',
        )
        self.teacher = self.make_user(
            'teacher_x', 'Волков', 'Виктор', self.teacher_role,
            birth_date=date(today.year - 45, 1, 1),
        )
        self.dean = self.make_user('dean_x', 'Гусева', 'Галина', self.dean_role)
        self.developer = self.make_user('dev_x', 'Дроздов', 'Дмитрий', self.dev_role)

    def make_user(self, username, last_name, first_name, role, group=None, **profile_fields):
        user = User.objects.create_user(
            username=username,
            password='***',
            first_name=first_name,
            last_name=last_name,
            email=f'{username}@example.ru',
        )
        profile = user.profile
        profile.role = role
        profile.group = group
        for name, value in profile_fields.items():
            setattr(profile, name, value)
        profile.save()
        return user

    def usernames(self, response):
        return {profile.user.username for profile in response.context['profiles']}

    # --- Доступ ---------------------------------------------------------

    def test_directory_available_to_managers_only(self):
        url = reverse('accounts:students')
        self.client.force_login(self.dean)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<h1>Пользователи</h1>')
        self.assertContains(response, 'Пользователи')

        for manager in (self.developer,):
            self.client.force_login(manager)
            self.assertEqual(self.client.get(url).status_code, 200)

        self.client.force_login(self.student_a)
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.logout()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_list_contains_users_of_every_role(self):
        self.client.force_login(self.dean)
        response = self.client.get(reverse('accounts:students'))
        names = self.usernames(response)
        self.assertSetEqual(
            names,
            {'student_a', 'student_b', 'teacher_x', 'dean_x', 'dev_x'},
        )
        self.assertEqual(response.context['total_count'], 5)
        self.assertEqual(response.context['filtered_count'], 5)

    # --- Множественные фильтры -----------------------------------------

    def test_role_filter_accepts_several_values(self):
        self.client.force_login(self.dean)
        response = self.client.get(reverse('accounts:students'), {
            'role': [self.student_role.id, self.teacher_role.id],
        })
        self.assertEqual(response.status_code, 200)
        self.assertSetEqual(self.usernames(response), {'student_a', 'student_b', 'teacher_x'})
        self.assertEqual(
            sorted(response.context['selected_role_ids']),
            sorted([self.student_role.id, self.teacher_role.id]),
        )

    def test_group_and_course_filters_accept_several_values(self):
        self.client.force_login(self.dean)
        by_group = self.client.get(reverse('accounts:students'), {
            'group': [self.group_a.id, self.group_b.id],
        })
        self.assertSetEqual(self.usernames(by_group), {'student_a', 'student_b'})

        by_course = self.client.get(reverse('accounts:students'), {'course': ['1', '2']})
        self.assertSetEqual(self.usernames(by_course), {'student_a', 'student_b'})

        only_second = self.client.get(reverse('accounts:students'), {'course': '2'})
        self.assertSetEqual(self.usernames(only_second), {'student_b'})

    def test_course_filter_honours_manual_override(self):
        self.student_a.profile.course_override = 4
        self.student_a.profile.save(update_fields=['course_override'])
        self.client.force_login(self.dean)
        response = self.client.get(reverse('accounts:students'), {'course': '4'})
        self.assertSetEqual(self.usernames(response), {'student_a'})
        response = self.client.get(reverse('accounts:students'), {'course': '1'})
        self.assertSetEqual(self.usernames(response), set())

    def test_institute_filter_accepts_several_values(self):
        self.client.force_login(self.dean)
        response = self.client.get(reverse('accounts:students'), {
            'institute': ['Институт А', 'Институт Б'],
        })
        self.assertSetEqual(self.usernames(response), {'student_a', 'student_b'})

        only_b = self.client.get(reverse('accounts:students'), {'institute': 'Институт Б'})
        self.assertSetEqual(self.usernames(only_b), {'student_b'})

    def test_institute_override_wins_over_group_institute(self):
        self.student_b.profile.institute_override = 'Институт А'
        self.student_b.profile.save(update_fields=['institute_override'])
        self.client.force_login(self.dean)
        response = self.client.get(reverse('accounts:students'), {'institute': 'Институт Б'})
        self.assertSetEqual(self.usernames(response), set())
        response = self.client.get(reverse('accounts:students'), {'institute': 'Институт А'})
        self.assertSetEqual(self.usernames(response), {'student_a', 'student_b'})

    def test_age_filter_and_sort(self):
        self.client.force_login(self.dean)
        response = self.client.get(reverse('accounts:students'))
        ages = {profile.user.username: profile.age for profile in response.context['profiles']}
        self.assertEqual(ages['student_a'], 20)
        self.assertEqual(ages['student_b'], 30)
        self.assertEqual(ages['teacher_x'], 45)
        self.assertIsNone(ages['dean_x'])

        filtered = self.client.get(reverse('accounts:students'), {'age_min': '20', 'age_max': '25'})
        self.assertSetEqual(self.usernames(filtered), {'student_a'})

        by_age = self.client.get(reverse('accounts:students'), {'sort': 'age', 'dir': 'desc'})
        ordered = [profile.user.username for profile in by_age.context['profiles']]
        self.assertEqual(ordered[0], 'teacher_x')
        self.assertEqual(ordered[1], 'student_b')

    def test_sort_by_name_group_course_institute_and_role(self):
        self.client.force_login(self.dean)
        by_name = self.client.get(reverse('accounts:students'), {'sort': 'name', 'dir': 'desc'})
        self.assertEqual(by_name.context['profiles'][0].user.username, 'dev_x')

        by_group = self.client.get(reverse('accounts:students'), {'sort': 'group'})
        grouped = [profile.user.username for profile in by_group.context['profiles']]
        self.assertEqual(grouped[:2], ['student_a', 'student_b'])

        by_course = self.client.get(reverse('accounts:students'), {'sort': 'course', 'dir': 'desc'})
        self.assertEqual(by_course.context['profiles'][0].user.username, 'student_b')

        by_institute = self.client.get(reverse('accounts:students'), {'sort': 'institute'})
        institute_profiles = list(by_institute.context['profiles'])
        institute_order = [profile.user.username for profile in institute_profiles]
        self.assertEqual(institute_order[:2], ['student_a', 'student_b'])
        self.assertIsNone(institute_profiles[-1].institute_name)

        by_role = self.client.get(reverse('accounts:students'), {'sort': 'role'})
        self.assertEqual(by_role.context['profiles'][0].user.username, 'dean_x')

        fallback = self.client.get(reverse('accounts:students'), {'sort': 'hacker', 'dir': 'sideways'})
        self.assertEqual(fallback.context['sort'], 'name')
        self.assertEqual(fallback.context['dir'], 'asc')

    def test_search_by_name_login_email_and_record_book(self):
        self.client.force_login(self.dean)
        for query, expected in (
            ('Борисов', {'student_b'}),
            ('Борисов Борис', {'student_b'}),
            ('student_a', {'student_a'}),
            ('teacher_x@example.ru', {'teacher_x'}),
            ('ЭК-201/07', {'student_b'}),
        ):
            response = self.client.get(reverse('accounts:students'), {'q': query})
            self.assertSetEqual(self.usernames(response), expected, query)

    def test_filter_checkboxes_are_multiple_not_single_select(self):
        self.client.force_login(self.dean)
        response = self.client.get(reverse('accounts:students'))
        content = response.content.decode()
        for name in ('role', 'group', 'course', 'institute'):
            self.assertIn(f'type="checkbox" name="{name}"', content)
        self.assertNotIn('multiple', content)

    # --- Профиль: просмотр и правка ------------------------------------

    def test_profile_opens_for_manager(self):
        self.client.force_login(self.dean)
        response = self.client.get(reverse('accounts:user_profile', args=[self.student_b.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Борисов Борис')
        self.assertContains(response, 'Студент')
        self.assertContains(response, 'ЭК-201')
        self.assertContains(response, 'Институт Б')
        self.assertContains(response, 'student_b@example.ru')
        self.assertContains(response, 'ЭК-201/07')

    def test_profile_has_editing_forms(self):
        self.client.force_login(self.dean)
        response = self.client.get(reverse('accounts:user_profile', args=[self.student_b.id]))
        main = response.content.decode().split('<main', 1)[1].split('</main>', 1)[0]
        self.assertIn('<form', main)
        self.assertIn('csrfmiddlewaretoken', main)
        for action in (
            'profile-save', 'ticket-save', 'contact-add', 'roles-save',
        ):
            self.assertIn(f'name="action" value="{action}"', main)
        self.assertIn('Сохранить данные', main)
        self.assertNotIn('profile_edit', main)
        self.assertNotIn('student_update', main)

    def test_profile_forbidden_for_student(self):
        url = reverse('accounts:user_profile', args=[self.student_a.id])
        self.client.force_login(self.student_b)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(
            self.client.post(url, {'action': 'profile-save', 'last_name': 'Взлом'}).status_code,
            403,
        )
        self.student_a.refresh_from_db()
        self.assertEqual(self.student_a.last_name, 'Антонов')

    def test_profile_post_without_action_changes_nothing(self):
        self.client.force_login(self.dean)
        url = reverse('accounts:user_profile', args=[self.student_a.id])
        response = self.client.post(url, {'role': self.teacher_role.id})
        self.assertEqual(response.status_code, 302)
        self.student_a.profile.refresh_from_db()
        self.assertEqual(self.student_a.profile.role, self.student_role)

    def test_profile_unknown_user_is_404(self):
        self.client.force_login(self.dean)
        self.assertEqual(
            self.client.get(reverse('accounts:user_profile', args=[999999])).status_code,
            404,
        )

    def test_navigation_link_is_renamed(self):
        self.client.force_login(self.dean)
        response = self.client.get(reverse('portal:dashboard'))
        self.assertContains(response, 'data-tip="Пользователи"')
        self.assertContains(response, 'cab-nav__lbl">Пользователи</span>')
        self.assertNotContains(response, 'cab-nav__lbl">Студенты</span>')


class MultiRoleUsersDirectoryTests(TestCase):
    """«Пользователи» с несколькими ролями: фильтр, таблица, сортировка.

    Основная роль — ``Profile.role``, дополнительные — ``Profile.roles``.
    Пользователь обязан находиться по любой своей роли, а в строке таблицы
    показываются все роли, основная первой.
    """

    def setUp(self):
        self.student_role = Role.objects.create(code='student', name='Студент', can_upload_works=True)
        self.monitor_role = Role.objects.create(code='monitor', name='Староста группы', can_grade=True)
        self.teacher_role = Role.objects.create(code='teacher', name='Преподаватель', can_create_courses=True)
        self.dean_role = Role.objects.create(code='dean', name='Деканат', can_manage_users=True)

        self.manager = self.make_user('dean_m', 'Морозова', 'Мария', self.dean_role)
        # Основная роль — преподаватель, дополнительные — студент и староста.
        self.multi = self.make_user('multi_x', 'Никитин', 'Никита', self.teacher_role)
        self.multi.profile.roles.set([self.student_role, self.monitor_role])
        # Основная — студент, вторая — староста: пересекается с multi_x.
        self.second = self.make_user('second_x', 'Орлова', 'Ольга', self.student_role)
        self.second.profile.roles.set([self.monitor_role])
        self.single = self.make_user('single_x', 'Петров', 'Пётр', self.teacher_role)

    def make_user(self, username, last_name, first_name, role):
        user = User.objects.create_user(
            username=username,
            password='***',
            first_name=first_name,
            last_name=last_name,
            email=f'{username}@example.ru',
        )
        profile = user.profile
        profile.role = role
        profile.save()
        return user

    def usernames(self, response):
        return {profile.user.username for profile in response.context['profiles']}

    def table_rows(self, response):
        tbody = response.content.decode().split('<tbody>', 1)[1].split('</tbody>', 1)[0]
        return tbody.split('<tr>')

    def row_for(self, response, username):
        return next(row for row in self.table_rows(response) if f'@{username}' in row)

    # --- Фильтр ---------------------------------------------------------

    def test_filter_finds_user_by_secondary_role(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse('accounts:students'), {'role': self.monitor_role.id})
        self.assertEqual(response.status_code, 200)
        self.assertSetEqual(self.usernames(response), {'multi_x', 'second_x'})
        self.assertEqual(response.context['filtered_count'], 2)

        only_primary = self.client.get(reverse('accounts:students'), {'role': self.student_role.id})
        self.assertSetEqual(self.usernames(only_primary), {'multi_x', 'second_x'})

    def test_two_role_filter_returns_union_without_duplicates(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse('accounts:students'), {
            'role': [self.student_role.id, self.monitor_role.id],
        })
        # multi_x подходит по обеим ролям, но строка одна.
        self.assertSetEqual(self.usernames(response), {'multi_x', 'second_x'})
        profiles = list(response.context['profiles'])
        self.assertEqual(len(profiles), 2)
        self.assertEqual(len({profile.pk for profile in profiles}), 2)
        self.assertEqual(response.context['filtered_count'], 2)
        self.assertEqual(response.context['total_count'], 4)

    # --- Таблица --------------------------------------------------------

    def test_table_shows_every_role_with_primary_first(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse('accounts:students'))

        row = self.row_for(response, 'multi_x')
        self.assertEqual(row.count('class="badge'), 3)
        self.assertLess(row.index('Преподаватель'), row.index('Студент'))
        self.assertLess(row.index('Студент'), row.index('Староста группы'))

        single_row = self.row_for(response, 'single_x')
        self.assertEqual(single_row.count('class="badge'), 1)
        self.assertIn('Преподаватель', single_row)
        self.assertNotIn('Староста группы', single_row)

    # --- Сортировка -----------------------------------------------------

    def test_role_sort_uses_primary_role_only(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse('accounts:students'), {'sort': 'role', 'dir': 'desc'})
        ordered = [profile.user.username for profile in response.context['profiles']]
        self.assertEqual(len(ordered), 4)
        # По основной роли: Студент (second_x), затем Преподаватель (multi_x,
        # single_x), затем Деканат (dean_m). Вторичная «Староста группы»
        # у multi_x на порядок не влияет.
        self.assertEqual(ordered[0], 'second_x')
        self.assertSetEqual(set(ordered[1:3]), {'multi_x', 'single_x'})
        self.assertEqual(ordered[3], 'dean_m')
