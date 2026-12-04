"""Профиль другого пользователя: полный просмотр и правка для менеджеров.

Проверяем, что страница ``/manage/users/<id>/`` повторяет свой профиль
(данные, роли, контакты, билет, успеваемость, история), что правки приходят
на тот же URL с полем ``action``, что роли сохраняются множественно и что
студент не может ни открыть, ни изменить чужой профиль.
"""
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.education.models import Course, Grade, Group

from .models import Contact, ProfileHistory, Role


class UserProfileEditTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student_role = Role.objects.create(
            code='student', name='Студент', can_upload_works=True
        )
        cls.monitor_role = Role.objects.create(
            code='monitor', name='Староста группы', can_grade=True
        )
        cls.teacher_role = Role.objects.create(
            code='teacher', name='Преподаватель', can_create_courses=True
        )
        cls.dean_role = Role.objects.create(
            code='dean', name='Деканат', can_manage_users=True
        )
        cls.developer_role = Role.objects.create(
            code='developer', name='Разработчик', can_manage_users=True, is_developer=True
        )
        cls.guest_role = Role.objects.create(code='guest', name='Гость')

        cls.group_a = Group.objects.create(
            code='ИСТ-101',
            program='09.03.02 Информационные системы и технологии',
            course=1,
            institute='Институт А',
        )
        cls.group_b = Group.objects.create(
            code='ЭК-201',
            program='38.03.01 Экономика',
            course=2,
            institute='Институт Б',
        )

        cls.dean = cls.make_user('dean_p', 'Белова', 'Ольга', cls.dean_role)
        cls.admin = cls.make_user('admin_p', 'Орлова', 'Мария', cls.dean_role)
        cls.developer = cls.make_user('dev_p', 'Кузнецов', 'Игорь', cls.developer_role)
        cls.student = cls.make_user(
            'student_p', 'Портнов', 'Георгий', cls.student_role, group=cls.group_a,
            record_book='ИСТ-101/24', phone='+7 900 111-22-33',
            ticket_number='25-2-040', enrollment_year=2024,
        )
        cls.guest = cls.make_user('guest_p', 'Смирнов', 'Семён', cls.guest_role)

        Contact.objects.create(
            user=cls.student, kind=Contact.KIND_PHONE, value='+7 900 111-22-33',
            label='личный', is_primary=True, order=1,
        )
        Contact.objects.create(
            user=cls.student, kind=Contact.KIND_TELEGRAM, value='@portnov',
            label='телеграм', order=2,
        )

        teacher = cls.make_user('teacher_p', 'Иванов', 'Пётр', cls.teacher_role)
        course = Course.objects.create(
            title='Математика', code='MATH', group=cls.group_a,
            teacher=teacher, semester=1,
        )
        Grade.objects.create(
            course=course, student=cls.student, kind=Grade.KIND_EXAM,
            value='5', date=date(2025, 1, 20), created_by=teacher,
        )

        # Смена группы создаёт запись истории через сигнал pre_save.
        cls.student.profile.group = cls.group_b
        cls.student.profile.save()

    @classmethod
    def make_user(cls, username, last_name, first_name, role, group=None, **profile_fields):
        user = User.objects.create_user(
            username=username,
            password='demo12345',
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

    def url(self, user=None):
        return reverse('accounts:user_profile', args=[(user or self.student).id])

    def form_data(self, **overrides):
        """Полный набор полей формы профиля — как его отправляет шаблон."""
        data = {
            'action': 'profile-save',
            'last_name': self.student.last_name,
            'first_name': self.student.first_name,
            'email': self.student.email,
            'phone': self.student.profile.phone,
            'group': self.student.profile.group_id or '',
            'subgroup': self.student.profile.subgroup,
            'course': self.student.profile.course_override or '',
            'enrollment_year': self.student.profile.enrollment_year or '',
            'institute': self.student.profile.institute_override or '',
            'department': self.student.profile.department,
            'record_book': self.student.profile.record_book,
        }
        data.update(overrides)
        return data

    # --- Доступ ---------------------------------------------------------

    def test_managers_open_profile(self):
        for manager in (self.dean, self.admin, self.developer):
            self.client.force_login(manager)
            response = self.client.get(self.url())
            self.assertEqual(response.status_code, 200, manager.username)
            self.assertContains(response, 'Портнов Георгий')
            self.assertContains(response, 'ЭК-201')

    def test_managers_can_post_profile_action(self):
        for manager in (self.dean, self.admin, self.developer):
            self.client.force_login(manager)
            response = self.client.post(self.url(), {
                'action': 'roles-save', 'roles': [self.student_role.id],
            })
            self.assertEqual(response.status_code, 302, manager.username)
        self.student.profile.refresh_from_db()
        self.assertEqual(self.student.profile.role, self.student_role)

    def test_student_gets_403_for_get_and_post(self):
        self.client.force_login(self.make_user('other_student', 'Антонов', 'Антон', self.student_role))
        url = self.url()
        self.assertEqual(self.client.get(url).status_code, 403)
        response = self.client.post(url, {'action': 'profile-save', 'last_name': 'Взлом'})
        self.assertEqual(response.status_code, 403)
        self.student.refresh_from_db()
        self.assertEqual(self.student.last_name, 'Портнов')

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response['Location'])

    # --- Содержимое страницы --------------------------------------------

    def test_profile_shows_every_block(self):
        self.client.force_login(self.dean)
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        for text in (
            'Данные пользователя', 'Роли', 'Контакты', 'Студенческий билет',
            'Успеваемость', 'История перемещений', '25-2-040', 'Математика',
            'Портнов Георгий', 'Студент',
        ):
            self.assertContains(response, text)

        self.assertNotContains(response, 'Гость: студенческие данные')
        self.assertFalse(response.context['is_guest'])
        self.assertEqual(len(response.context['performance']), 1)
        self.assertTrue(response.context['history_events'])

    def test_guest_profile_hides_student_blocks(self):
        self.client.force_login(self.dean)
        response = self.client.get(self.url(self.guest))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['is_guest'])
        self.assertEqual(response.context['performance'], [])
        self.assertEqual(response.context['history_events'], [])

        content = response.content.decode()
        self.assertIn('Смирнов Семён', content)
        self.assertIn('Роли', content)
        self.assertIn('Контакты', content)
        for hidden in ('Студенческий билет', 'Успеваемость', 'История перемещений'):
            self.assertNotIn(hidden, content)
        # Студенческих полей нет и в форме данных.
        self.assertNotIn('name="group"', content)
        self.assertNotIn('name="record_book"', content)
        self.assertNotIn('name="ticket_number"', content)

    # --- Правка данных --------------------------------------------------

    def test_profile_save_updates_name_phone_and_group(self):
        self.client.force_login(self.dean)
        response = self.client.post(self.url(), self.form_data(
            last_name='Портнова',
            first_name='Галина',
            phone='+7 900 555-44-33',
            group=self.group_a.id,
            subgroup='б',
            course='3',
            enrollment_year='2023',
            institute='Институт А',
            department='Информационных технологий',
            record_book='ИСТ-101/23',
        ))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], self.url())

        self.student.refresh_from_db()
        self.student.profile.refresh_from_db()
        self.assertEqual(self.student.last_name, 'Портнова')
        self.assertEqual(self.student.first_name, 'Галина')
        self.assertEqual(self.student.profile.phone, '+7 900 555-44-33')
        self.assertEqual(self.student.profile.group, self.group_a)
        self.assertEqual(self.student.profile.subgroup, 'б')
        self.assertEqual(self.student.profile.course_override, 3)
        self.assertEqual(self.student.profile.enrollment_year, 2023)
        self.assertEqual(self.student.profile.department, 'Информационных технологий')
        self.assertEqual(self.student.profile.record_book, 'ИСТ-101/23')

    def test_profile_save_does_not_touch_username_or_password(self):
        old_username = self.student.username
        old_password = self.student.password
        self.client.force_login(self.dean)
        self.client.post(self.url(), self.form_data(
            email='new-portnov@example.ru',
        ))
        self.student.refresh_from_db()
        self.assertEqual(self.student.username, old_username)
        self.assertEqual(self.student.password, old_password)
        self.assertEqual(self.student.email, 'new-portnov@example.ru')
        # Вход по-прежнему работает со старым паролем.
        self.assertTrue(self.client.login(username=old_username, password='demo12345'))

    def test_profile_save_with_duplicate_email_is_rejected(self):
        self.client.force_login(self.dean)
        self.client.post(self.url(), self.form_data(email=self.dean.email))
        self.student.refresh_from_db()
        self.assertEqual(self.student.email, 'student_p@example.ru')

    def test_guest_profile_save_ignores_student_fields(self):
        self.client.force_login(self.dean)
        response = self.client.post(self.url(self.guest), {
            'action': 'profile-save',
            'last_name': 'Смирнова',
            'first_name': 'Светлана',
            'email': 'guest-new@example.ru',
            'phone': '+7 900 777-66-55',
            'group': self.group_a.id,
            'record_book': 'ВЗЛОМ-01',
            'enrollment_year': '2020',
        })
        self.assertEqual(response.status_code, 302)
        self.guest.refresh_from_db()
        profile = self.guest.profile
        profile.refresh_from_db()
        self.assertEqual(self.guest.last_name, 'Смирнова')
        self.assertEqual(profile.phone, '+7 900 777-66-55')
        self.assertIsNone(profile.group_id)
        self.assertEqual(profile.record_book, '')
        self.assertIsNone(profile.enrollment_year)

    def test_guest_ticket_save_is_rejected(self):
        self.client.force_login(self.dean)
        self.client.post(self.url(self.guest), {
            'action': 'ticket-save', 'ticket_number': '99-9-999',
        })
        self.guest.profile.refresh_from_db()
        self.assertEqual(self.guest.profile.ticket_number, '')

    # --- Билет ----------------------------------------------------------

    def test_ticket_save_updates_ticket_fields(self):
        self.client.force_login(self.dean)
        response = self.client.post(self.url(), {
            'action': 'ticket-save',
            'ticket_number': '26-1-777',
            'ticket_order': '№ 1234-с от 01.09.2025',
            'ticket_issue_date': '2025-09-01',
            'education_level': 'bachelor',
            'study_form': 'full_time',
            'direction': '09.03.02 Информационные системы и технологии',
        })
        self.assertEqual(response.status_code, 302)
        profile = self.student.profile
        profile.refresh_from_db()
        self.assertEqual(profile.ticket_number, '26-1-777')
        self.assertEqual(profile.ticket_order, '№ 1234-с от 01.09.2025')
        self.assertEqual(profile.ticket_issue_date, date(2025, 9, 1))
        self.assertEqual(profile.education_level, 'bachelor')
        self.assertEqual(profile.study_form, 'full_time')
        self.assertEqual(profile.direction, '09.03.02 Информационные системы и технологии')

    # --- Контакты -------------------------------------------------------

    def test_contact_add_appends_contact_to_target_user(self):
        self.client.force_login(self.dean)
        before = Contact.objects.filter(user=self.student).count()
        response = self.client.post(self.url(), {
            'action': 'contact-add',
            'kind': Contact.KIND_VK,
            'value': '@portnov_vk',
            'label': 'вконтакте',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Contact.objects.filter(user=self.student).count(), before + 1)
        self.assertFalse(Contact.objects.filter(user=self.dean, value='@portnov_vk').exists())
        contact = Contact.objects.get(user=self.student, value='@portnov_vk')
        self.assertEqual(contact.kind, Contact.KIND_VK)

    def test_contact_save_updates_target_contact(self):
        contact = Contact.objects.filter(user=self.student, kind=Contact.KIND_TELEGRAM).first()
        self.client.force_login(self.dean)
        response = self.client.post(self.url(), {
            'action': 'contact-save',
            'contact_id': contact.pk,
            'kind': Contact.KIND_TELEGRAM,
            'value': '@portnov_new',
            'label': 'основной телеграм',
        })
        self.assertEqual(response.status_code, 302)
        contact.refresh_from_db()
        self.assertEqual(contact.value, '@portnov_new')
        self.assertEqual(contact.label, 'основной телеграм')

    def test_contact_delete_removes_target_contact(self):
        contact = Contact.objects.filter(user=self.student, kind=Contact.KIND_TELEGRAM).first()
        self.client.force_login(self.dean)
        response = self.client.post(self.url(), {
            'action': 'contact-delete', 'contact_id': contact.pk,
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Contact.objects.filter(pk=contact.pk).exists())

    def test_contact_primary_switches_primary(self):
        contact = Contact.objects.filter(user=self.student, kind=Contact.KIND_TELEGRAM).first()
        self.client.force_login(self.dean)
        response = self.client.post(self.url(), {
            'action': 'contact-primary', 'contact_id': contact.pk,
        })
        self.assertEqual(response.status_code, 302)
        contact.refresh_from_db()
        self.assertTrue(contact.is_primary)
        primaries = Contact.objects.filter(user=self.student, is_primary=True)
        self.assertEqual(list(primaries), [contact])

    def test_contact_actions_cannot_touch_foreign_contact(self):
        foreign = Contact.objects.create(
            user=self.dean, kind=Contact.KIND_PHONE, value='+7 900 000-00-01',
        )
        self.client.force_login(self.dean)
        for action in ('contact-delete', 'contact-primary', 'contact-save'):
            response = self.client.post(self.url(), {
                'action': action, 'contact_id': foreign.pk, 'value': '+7 900 000-00-02',
            })
            self.assertEqual(response.status_code, 404, action)
        self.assertTrue(Contact.objects.filter(pk=foreign.pk).exists())

    # --- Роли -----------------------------------------------------------

    def test_roles_save_keeps_multiple_and_first_is_primary(self):
        self.client.force_login(self.dean)
        response = self.client.post(self.url(), {
            'action': 'roles-save',
            'roles': [self.teacher_role.id, self.monitor_role.id],
        })
        self.assertEqual(response.status_code, 302)
        profile = self.student.profile
        profile.refresh_from_db()
        self.assertEqual(profile.role, self.teacher_role)
        self.assertSetEqual(
            set(profile.roles.values_list('code', flat=True)),
            {'teacher', 'monitor'},
        )
        # Основная роль гарантированно входит в полный набор ролей.
        self.assertSetEqual(
            {role.code for role in profile.all_roles}, {'teacher', 'monitor'},
        )

        page = self.client.get(self.url())
        self.assertContains(page, 'Преподаватель')
        self.assertContains(page, 'Староста группы')

    def test_roles_save_requires_at_least_one_role(self):
        self.client.force_login(self.dean)
        response = self.client.post(self.url(), {'action': 'roles-save'})
        self.assertEqual(response.status_code, 302)
        profile = self.student.profile
        profile.refresh_from_db()
        self.assertEqual(profile.role, self.student_role)
        self.assertEqual(list(profile.roles.values_list('code', flat=True)), [])

    def test_dean_cannot_assign_developer_role(self):
        self.client.force_login(self.dean)
        response = self.client.post(self.url(), {
            'action': 'roles-save',
            'roles': [self.student_role.id, self.developer_role.id],
        })
        self.assertEqual(response.status_code, 302)
        profile = self.student.profile
        profile.refresh_from_db()
        self.assertNotIn(self.developer_role, profile.all_roles)
        self.assertEqual(profile.role, self.student_role)

    def test_dean_cannot_strip_existing_developer_role(self):
        self.client.force_login(self.dean)
        self.client.post(self.url(self.developer), {
            'action': 'roles-save', 'roles': [self.student_role.id],
        })
        profile = self.developer.profile
        profile.refresh_from_db()
        codes = {role.code for role in profile.all_roles}
        self.assertIn('developer', codes)
        self.assertIn('student', codes)
        self.assertEqual(profile.role, self.developer_role)

    def test_developer_can_assign_developer_role(self):
        self.client.force_login(self.developer)
        response = self.client.post(self.url(), {
            'action': 'roles-save',
            'roles': [self.developer_role.id, self.student_role.id],
        })
        self.assertEqual(response.status_code, 302)
        profile = self.student.profile
        profile.refresh_from_db()
        self.assertEqual(profile.role, self.developer_role)
        self.assertSetEqual(
            set(profile.roles.values_list('code', flat=True)),
            {'developer', 'student'},
        )

    # --- Прочее ---------------------------------------------------------

    def test_unknown_action_redirects_without_changes(self):
        self.client.force_login(self.dean)
        response = self.client.post(self.url(), {'action': 'delete-everything'})
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.last_name, 'Портнов')
        self.assertFalse(ProfileHistory.objects.filter(user=self.student).count() == 0)

    def test_profile_page_has_no_login_or_password_fields(self):
        self.client.force_login(self.dean)
        response = self.client.get(self.url())
        self.assertNotContains(response, 'name="username"')
        self.assertNotContains(response, 'name="password"')
        self.assertNotContains(response, 'name="new_password1"')
