"""Стипендия: расчёт по успеваемости, статусы и советы."""
from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Profile, Role
from apps.education.models import Course, Grade, Group
from apps.portal import stipends

NBSP = '\u00a0'


def make_student(username='stipstudent', *, marks=(), credits=0, semester=3, course=2,
                 study_form=Profile.FORM_FULL_TIME, level=Profile.LEVEL_BACHELOR,
                 extra_grades=()):
    """Студент с группой и отдельной дисциплиной на каждую оценку.

    Grade уникален по (course, student, kind), поэтому каждая оценка живёт
    в своей дисциплине — так же, как в реальной зачётке по разным предметам.
    ``extra_grades`` — кортежи (код, kind, значение, семестр) для сценариев
    «несколько видов контроля по одной дисциплине» и старых семестров.
    """
    user = get_user_model().objects.create_user(username, password='demo12345')
    group = Group.objects.create(code=f'ИСТ-{username[:3]}', program='ИСТ', course=course,
                                 institute='ИЭИ')
    profile = user.profile
    profile.role, _ = Role.objects.get_or_create(code='student', defaults={'name': 'Студент'})
    profile.group = group
    profile.study_form = study_form
    profile.education_level = level
    profile.save()
    for index, mark in enumerate(marks):
        discipline = Course.objects.create(
            title=f'Дисциплина {username} {index + 1}', code=f'D{index + 1}', group=group,
            teacher=user, semester=semester,
        )
        Grade.objects.create(course=discipline, student=user, kind=Grade.KIND_EXAM,
                             value=str(mark), date=date(2026, 1, 10 + index), created_by=user)
    if credits:
        discipline = Course.objects.create(title=f'Зачёт {username}', code='Z1', group=group,
                                           teacher=user, semester=semester)
        Grade.objects.create(course=discipline, student=user, kind=Grade.KIND_CREDIT,
                             value='зачтено', date=date(2026, 1, 25), created_by=user)
    for suffix, kind, value, sem in extra_grades:
        discipline, _ = Course.objects.get_or_create(
            code=f'X{suffix}', group=group,
            defaults={'title': f'Доп. {suffix}', 'teacher': user, 'semester': sem},
        )
        Grade.objects.create(course=discipline, student=user, kind=kind,
                             value=value, date=date(2026, 1, 28), created_by=user)
    return user


class AcademicAwardTests(TestCase):
    """Ставки приказа № 1021: база, ×1,8 и ×2,5."""

    def test_all_fives_give_excellent_rate(self):
        award = stipends.academic_award([5, 5, 5], 1, [])
        self.assertEqual(award['amount'], stipends.ACADEMIC_EXCELLENT)
        self.assertEqual(award['status'], 'yes')
        self.assertEqual(award['multiplier'], 2.5)

    def test_mixed_four_and_five_give_good_excellent_rate(self):
        award = stipends.academic_award([5, 4, 4], 1, [])
        self.assertEqual(award['amount'], stipends.ACADEMIC_GOOD_EXCELLENT)
        self.assertEqual(award['multiplier'], 1.8)

    def test_only_fours_give_base_rate(self):
        award = stipends.academic_award([4, 4], 1, [])
        self.assertEqual(award['amount'], stipends.ACADEMIC_BASE)
        self.assertEqual(award['multiplier'], 1.0)

    def test_three_blocks_scholarship(self):
        award = stipends.academic_award([4, 3], 1, [])
        self.assertEqual(award['amount'], 0)
        self.assertEqual(award['status'], 'no')

    def test_failed_credit_blocks_scholarship(self):
        award = stipends.academic_award([5], 0, [{'value': 'не зачтено'}])
        self.assertEqual(award['amount'], 0)
        self.assertEqual(award['status'], 'no')

    def test_credits_only_give_base_rate(self):
        award = stipends.academic_award([], 3, [])
        self.assertEqual(award['amount'], stipends.ACADEMIC_BASE)
        self.assertEqual(award['status'], 'yes')

    def test_no_grades_is_pending_not_zero(self):
        award = stipends.academic_award([], 0, [])
        self.assertEqual(award['status'], 'wait')
        self.assertEqual(award['amount'], 0)


class AttestationFilterTests(TestCase):
    """В расчёт идут только итоговые оценки, по дисциплине — одна."""

    def test_control_work_is_ignored(self):
        student = make_student('ctrl', marks=[5],
                               extra_grades=[('t', Grade.KIND_TEST, '3', 3)])
        forecast = stipends.forecast(student.profile, Grade.objects.filter(student=student))
        self.assertEqual(forecast.total, stipends.ACADEMIC_EXCELLENT)
        self.assertEqual(forecast.debts, 0)

    def test_exam_and_control_work_count_discipline_once(self):
        student = make_student('dupe', marks=[4],
                               extra_grades=[('d1', Grade.KIND_TEST, '5', 3)])
        forecast = stipends.forecast(student.profile, Grade.objects.filter(student=student))
        # только экзамен: «4» = базовая ставка, контрольная не поднимает до ×1,8
        self.assertEqual(forecast.total, stipends.ACADEMIC_BASE)

    def test_old_semester_debt_blocks_scholarship(self):
        student = make_student('olddebt', marks=[5, 5],
                               extra_grades=[('old', Grade.KIND_EXAM, '2', 2)])
        forecast = stipends.forecast(student.profile, Grade.objects.filter(student=student))
        self.assertEqual(forecast.debts, 1)
        self.assertEqual(forecast.total, 0)
        self.assertIn('не назначается', forecast.summary)


class PgasTests(TestCase):
    """Надбавка ПГАС — приложение № 1 к приказу № 1021."""

    def test_extra_by_course_for_bachelor(self):
        self.assertEqual(stipends.pgas_extra('bachelor', 1), 2000)
        self.assertEqual(stipends.pgas_extra('bachelor', 2), 4500)
        self.assertEqual(stipends.pgas_extra('bachelor', 3), 5400)
        self.assertEqual(stipends.pgas_extra('bachelor', 4), 6300)

    def test_master_has_own_rates(self):
        self.assertEqual(stipends.pgas_extra('master', 1), 5175)
        self.assertEqual(stipends.pgas_extra('master', 2), 6750)

    def test_no_extra_outside_covered_courses(self):
        self.assertIsNone(stipends.pgas_extra('bachelor', 5))
        self.assertIsNone(stipends.pgas_extra('master', 3))
        self.assertIsNone(stipends.pgas_extra('bachelor', None))

    def test_social_boost_only_first_two_courses_of_bachelor(self):
        common = {'full_time': True, 'academic_ok': True, 'level': 'bachelor'}
        self.assertEqual(stipends.social_boost_amount(1, **common), stipends.SOCIAL_BOOST)
        self.assertEqual(stipends.social_boost_amount(2, **common), stipends.SOCIAL_BOOST)
        self.assertIsNone(stipends.social_boost_amount(3, **common))

    def test_social_boost_needs_full_time_and_passed_session(self):
        self.assertIsNone(stipends.social_boost_amount(
            1, full_time=False, academic_ok=True, level='bachelor'))
        self.assertIsNone(stipends.social_boost_amount(
            1, full_time=True, academic_ok=False, level='bachelor'))

    def test_social_boost_total_respects_federal_floor(self):
        # минимум применяется к сумме «академическая + повышенная ГСС»
        self.assertEqual(stipends.social_boost_total(stipends.ACADEMIC_BASE),
                         stipends.SOCIAL_SUM_FLOOR_2026 - stipends.ACADEMIC_BASE)
        self.assertEqual(stipends.social_boost_total(stipends.ACADEMIC_EXCELLENT),
                         stipends.SOCIAL_BOOST)


class StipendiaViewTests(TestCase):
    """Страница ЛК: прогноз, статусы и советы."""

    def test_student_sees_own_forecast(self):
        user = make_student(marks=[5, 4], credits=1)
        self.client.force_login(user)
        response = self.client.get(reverse('portal:stipendia'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Расчёт за 3 семестр')
        # «4» и «5» — коэффициент ×1,8
        self.assertContains(response, f'4{NBSP}374')
        self.assertContains(response, 'Условия и статусы')
        self.assertContains(response, 'Как увеличить')
        self.assertContains(response, 'Ставки и основания')
        self.assertNotContains(response, 'Раздел в разработке')

    def test_three_blocks_and_tip_appears(self):
        user = make_student(marks=[3])
        self.client.force_login(user)
        response = self.client.get(reverse('portal:stipendia'))
        self.assertContains(response, 'не назначается')
        self.assertContains(response, 'Пересдать долг или тройку')

    def test_failed_exam_offers_debt_tip(self):
        user = make_student(marks=[2])
        self.client.force_login(user)
        response = self.client.get(reverse('portal:stipendia'))
        self.assertContains(response, 'Пересдать долг или тройку')

    def test_excellent_student_gets_higher_rate(self):
        user = make_student(marks=[5, 5, 5])
        self.client.force_login(user)
        response = self.client.get(reverse('portal:stipendia'))
        self.assertContains(response, f'6{NBSP}075')

    def test_part_time_student_gets_no_state_scholarship(self):
        user = make_student(marks=[5, 5], study_form=Profile.FORM_CORRESPONDENCE)
        self.client.force_login(user)
        response = self.client.get(reverse('portal:stipendia'))
        self.assertContains(response, 'только очная форма')
        self.assertContains(response, 'не назначается: не очная форма')
        # ни ПГАС, ни соцстипендия не предлагаются
        self.assertNotContains(response, 'Оформить ПГАС')

    def test_unknown_study_form_is_not_a_refusal(self):
        user = make_student(marks=[5, 5], study_form='')
        self.client.force_login(user)
        response = self.client.get(reverse('portal:stipendia'))
        self.assertContains(response, 'форма обучения не указана')
        self.assertContains(response, 'нужно подтвердить')

    def test_no_grades_says_there_is_no_forecast(self):
        user = make_student(marks=[])
        self.client.force_login(user)
        response = self.client.get(reverse('portal:stipendia'))
        self.assertContains(response, 'прогноз появится после аттестации')
        self.assertNotContains(response, 'стипендия назначается.')

    def test_teacher_sees_explanation_instead_of_personal_forecast(self):
        teacher = get_user_model().objects.create_user('stipteacher', password='demo12345')
        teacher.profile.role, _ = Role.objects.get_or_create(
            code='teacher', defaults={'name': 'Преподаватель'},
        )
        teacher.profile.save()
        self.client.force_login(teacher)
        response = self.client.get(reverse('portal:stipendia'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Стипендия считается для студентов')
        self.assertNotContains(response, 'id="stipTotal"')
        # справочник ставок доступен всем
        self.assertContains(response, 'Ставки и основания')

    def test_guest_is_redirected_to_login(self):
        response = self.client.get(reverse('portal:stipendia'))
        self.assertEqual(response.status_code, 302)

    def test_pgas_toggle_does_not_double_count(self):
        """В итог попадает только академическая: надбавка включается галочкой."""
        user = make_student(marks=[5, 4])
        self.client.force_login(user)
        content = self.client.get(reverse('portal:stipendia')).content.decode()
        forecast = stipends.forecast(user.profile, Grade.objects.filter(student=user))
        self.assertEqual(forecast.total, stipends.ACADEMIC_GOOD_EXCELLENT)
        self.assertIn('data-stip-add="4500"', content)
        self.assertIn(
            f'id="stipTotal" aria-live="polite" aria-atomic="true">'
            f'{stipends.ACADEMIC_GOOD_EXCELLENT:,}'.replace(',', NBSP),
            content,
        )

    def test_master_student_gets_master_pgas_rate(self):
        user = make_student('masterstudent', marks=[5, 5], course=1,
                            level=Profile.LEVEL_MASTER)
        self.client.force_login(user)
        content = self.client.get(reverse('portal:stipendia')).content.decode()
        self.assertIn('data-stip-add="5175"', content)
