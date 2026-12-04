"""Личный кабинет: обзор, профиль и зачётная книжка."""
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.accounts.forms import ContactForm, ProfileEmailForm, ProfileGroupForm, ProfilePhoneForm
from apps.accounts.models import Contact, Profile, ProfileHistory
from apps.accounts.performance import performance_by_semester, total_average
from apps.accounts.permissions import get_role
from apps.education.models import Enrollment, Grade, Group
from apps.education.rating import course_rating


def home(request):
    if request.user.is_authenticated:
        return redirect('portal:dashboard')
    return redirect('accounts:login')


def numeric_average(grades):
    values = [g.numeric for g in grades if g.numeric is not None]
    return round(sum(values) / len(values), 2) if values else None


@login_required
def stipendia_view(request):
    return render(request, 'portal/stipendia.html')


def study_overview(user):
    """Дисциплины студента с рейтингом — связка профиля с разделом «Курсы».

    Рейтинг считается той же функцией, что и в журнале преподавателя,
    поэтому цифры в профиле и в курсе всегда совпадают.
    """
    enrollments = (
        Enrollment.objects.filter(student=user)
        .select_related('course', 'course__teacher')
        .prefetch_related('course__control_points__weights')
        .order_by('course__title')
    )
    rows = []
    for enrollment in enrollments:
        course = enrollment.course
        rating = course_rating(course, student=user)
        rows.append({
            'course': course,
            'rating': rating['rating'],
            'possible': rating['possible'],
            'threshold': rating['threshold'],
            'verdict': rating['verdict'],
            'verdict_label': rating['verdict_label'],
            'reasons': rating['reasons'],
        })
    return rows


UNIVERSITY_SHORT = 'БГИТУ'


def _group_meta(code, groups):
    """Институт, направление и курс группы по её коду — для истории."""
    group = groups.get(code) if code else None
    if group is None:
        return {}
    return {
        'institute': group.institute or '',
        'program': group.program or '',
        'course': group.course,
    }


def _course_label(value):
    """Курс в человеческом виде: 1 → «1 курс», пусто → «—»."""
    return f'{value} курс' if value else '—'


def profile_history_events(profile):
    """Хронология перемещений: сначала поступление, затем переводы.

    Запись о зачислении, которую сигнал создаёт при первом назначении группы,
    хранит пустое «было» и дату создания, а не дату приказа. Поэтому событие
    поступления собирается из данных профиля (год поступления, дата билета,
    первая известная группа), а из истории берутся только переводы. Для
    перевода показываются вуз и группа до/после, для поступления — группа,
    институт, направление и курс.
    """
    user = profile.user
    records = list(ProfileHistory.objects.filter(user=user).order_by('created_at', 'pk'))
    group_records = [record for record in records if record.kind == ProfileHistory.KIND_GROUP]

    codes = set()
    for record in group_records:
        if record.from_value:
            codes.add(record.from_value)
        if record.to_value:
            codes.add(record.to_value)
    if profile.group_id:
        codes.add(profile.group.code)
    groups = {group.code: group for group in Group.objects.filter(code__in=codes)}

    # Первая группа: «откуда» первого перевода; если переводов нет — «куда»
    # записи о зачислении; если истории нет вовсе — текущая группа.
    first_group = ''
    for record in group_records:
        if record.from_value:
            first_group = record.from_value
            break
    if not first_group:
        for record in group_records:
            if record.to_value:
                first_group = record.to_value
                break
    if not first_group and profile.group_id:
        first_group = profile.group.code

    events = []
    enrolled_on = profile.ticket_issue_date
    if enrolled_on is None and profile.enrollment_year:
        enrolled_on = date(profile.enrollment_year, 9, 1)

    if first_group or enrolled_on:
        meta = _group_meta(first_group, groups)
        notes = []
        if meta.get('institute'):
            notes.append(f"Институт: {meta['institute']}")
        if meta.get('program'):
            notes.append(f"Направление: {meta['program']}")
        if meta.get('course'):
            notes.append(_course_label(meta['course']))
        events.append({
            'kind': 'enrollment',
            'label': 'Поступление',
            'is_group': True,
            'date_label': enrolled_on.strftime('%d.%m.%Y') if enrolled_on else '',
            'date_iso': enrolled_on.isoformat() if enrolled_on else '',
            'from_group': '',
            'to_group': first_group,
            'from_value': '',
            'to_value': first_group,
            'notes': notes,
        })

    for record in records:
        if record.kind == ProfileHistory.KIND_GROUP:
            # Зачисление уже показано первым событием — пустое «было» пропускаем.
            if not record.from_value:
                continue
            before = _group_meta(record.from_value, groups)
            after = _group_meta(record.to_value, groups)
            notes = []
            if before.get('institute') or after.get('institute'):
                if before.get('institute') != after.get('institute'):
                    notes.append(
                        f"Институт: {before.get('institute') or '—'} → {after.get('institute') or '—'}"
                    )
                elif before.get('institute'):
                    notes.append(f"Институт: {before['institute']}")
            if before.get('program') != after.get('program'):
                notes.append(
                    f"Направление: {before.get('program') or '—'} → {after.get('program') or '—'}"
                )
            if before.get('course') != after.get('course'):
                notes.append(
                    f"{_course_label(before.get('course'))} → {_course_label(after.get('course'))}"
                )
            if not notes and record.comment:
                notes = [line.strip() for line in record.comment.splitlines() if line.strip()]
            moved_at = timezone.localtime(record.created_at)
            events.append({
                'kind': 'transfer' if record.to_value else 'expulsion',
                'label': 'Перевод' if record.to_value else 'Отчисление',
                'is_group': True,
                'date_label': moved_at.strftime('%d.%m.%Y'),
                'date_iso': moved_at.date().isoformat(),
                'from_group': record.from_value,
                'to_group': record.to_value,
                'from_value': record.from_value,
                'to_value': record.to_value,
                'notes': notes,
            })
        else:
            # Ручные записи об институте/направлении/курсе — как есть.
            changed_at = timezone.localtime(record.created_at)
            events.append({
                'kind': record.kind,
                'label': record.get_kind_display().capitalize(),
                'is_group': False,
                'date_label': changed_at.strftime('%d.%m.%Y'),
                'date_iso': changed_at.date().isoformat(),
                'from_group': '',
                'to_group': '',
                'from_value': record.from_value,
                'to_value': record.to_value,
                'notes': [line.strip() for line in record.comment.splitlines() if line.strip()],
            })

    return events


@login_required
def profile_view(request):
    """Профиль: фото и ФИО, контакты с группой, билет, успеваемость, история."""
    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)

    if request.method == 'POST':
        action = (request.POST.get('action') or '').strip()

        if action == 'group-save':
            form = ProfileGroupForm(request.POST, instance=profile)
            if form.is_valid():
                form.save()
                messages.success(request, 'Группа обновлена.')
            else:
                for errors in form.errors.values():
                    for error in errors:
                        messages.error(request, error)
            return redirect('portal:profile')

        if action == 'email-save':
            form = ProfileEmailForm(request.POST, user=user)
            if form.is_valid():
                old_email = user.email
                email_contact = (
                    user.contacts.filter(kind=Contact.KIND_EMAIL, is_primary=True).first()
                    or user.contacts.filter(kind=Contact.KIND_EMAIL).first()
                )
                with transaction.atomic():
                    form.save()
                    if email_contact is not None and (
                        not email_contact.value
                        or email_contact.value.lower() == old_email.lower()
                        or email_contact.is_primary
                    ):
                        email_contact.value = user.email
                        email_contact.save(update_fields=['value'])
                messages.success(request, 'Почта обновлена.')
            else:
                for errors in form.errors.values():
                    for error in errors:
                        messages.error(request, error)
            return redirect('portal:profile')

        if action == 'phone-save':
            form = ProfilePhoneForm(request.POST, profile=profile)
            if form.is_valid():
                form.save()
                messages.success(request, 'Телефон обновлён.')
            else:
                for errors in form.errors.values():
                    for error in errors:
                        messages.error(request, error)
            return redirect('portal:profile')

        if action == 'contact-save':
            contact = get_object_or_404(Contact, pk=request.POST.get('contact_id') or 0, user=user)
            form = ContactForm(request.POST, instance=contact)
            if form.is_valid():
                with transaction.atomic():
                    if form.cleaned_data.get('is_primary'):
                        Contact.objects.filter(user=user, is_primary=True).exclude(
                            pk=contact.pk
                        ).update(is_primary=False)
                    form.save()
                messages.success(request, f'Контакт «{contact.get_kind_display()}» обновлён.')
            else:
                for errors in form.errors.values():
                    for error in errors:
                        messages.error(request, error)
            return redirect('portal:profile')

        return redirect('portal:profile')

    contacts = [
        contact for contact in user.contacts.all()
        if not (
            contact.kind == Contact.KIND_EMAIL
            and contact.value.strip().lower() == (user.email or '').strip().lower()
        )
    ]
    has_phone_contact = any(contact.kind == Contact.KIND_PHONE for contact in contacts)
    show_group = bool(profile.group_id) or getattr(get_role(user), 'code', '') == 'student'

    return render(request, 'portal/profile.html', {
        'profile': profile,
        'role': get_role(user),
        'performance': performance_by_semester(user),
        'total_average': total_average(user),
        'history_events': profile_history_events(profile),
        'study': study_overview(user),
        'contacts': contacts,
        'contact_kinds': Contact.KIND_CHOICES,
        'show_group': show_group,
        'university_short': UNIVERSITY_SHORT,
        'legacy_phone': '' if has_phone_contact else profile.phone,
        'group_form': ProfileGroupForm(instance=profile),
        'email_form': ProfileEmailForm(user=user, initial={'email': user.email}),
        'phone_form': ProfilePhoneForm(profile=profile, initial={'phone': profile.phone}),
    })


@login_required
def dashboard(request):
    """Обзор — раздел в разработке; дашборд соберём последним."""
    return render(request, 'portal/dashboard.html')


@login_required
def grades_view(request):
    user = request.user
    grades = list(
        Grade.objects.filter(student=user).select_related('course', 'course__teacher', 'course__group').order_by(
            'course__title', 'kind'
        )
    )
    by_course = {}
    for grade in grades:
        by_course.setdefault(grade.course, []).append(grade)
    rows = []
    for course, items in by_course.items():
        rows.append({'course': course, 'grades': items, 'average': numeric_average(items)})
    return render(request, 'portal/grades.html', {
        'rows': rows,
        'average': numeric_average(grades),
        'debts': [g for g in grades if g.is_fail],
        'grades_count': len(grades),
    })
