"""Стипендия: расчёт по успеваемости, статусы и советы, как её увеличить.

Источник ставок — приказ БГИТУ № 1021 от 29.06.2023 «О размерах
государственных стипендий» (последний опубликованный приказ на
bgitu.ru/sveden/grants/). Приложение № 1 к нему: надбавка ПГАС зависит от
уровня образования и курса; п. 8–9: повышенная социальная.

Правила, чтобы прогноз не врал:
* в расчёт идут только итоговые виды контроля (экзамен, зачёт, курсовая);
  контрольные — текущая успеваемость, не аттестация;
* по одной дисциплине берётся одна оценка: экзамен важнее курсовой,
  курсовая важнее зачёта;
* незакрытый долг блокирует стипендию независимо от семестра;
* всё, что нельзя вывести из базы (право на соцстипендию, бюджет/платно,
  достижения для ПГАС), отдаётся статусом «нужно подтвердить», а не суммой.
"""
from __future__ import annotations

from dataclasses import dataclass, field

ACADEMIC_BASE = 2430
ACADEMIC_GOOD_EXCELLENT = 4374
ACADEMIC_EXCELLENT = 6075
SOCIAL = 3650
# повышенная социальная включает обычную социальную 3 650 ₽
SOCIAL_BOOST = 10055
SOCIAL_BOOST_SINGLE_PARENT = 12355
# письмо Минобрнауки № МН-11/57: сумма ГАС + повышенная социальная для
# студентов 1–2 курсов с 01.01.2026 не ниже этой величины (не сама ГСС).
SOCIAL_SUM_FLOOR_2026 = 15453

# приказ № 1021, приложение № 1: надбавка к ГАС за особые достижения
PGAS_EXTRA = {
    ('bachelor', 1): 2000,
    ('bachelor', 2): 4500,
    ('bachelor', 3): 5400,
    ('bachelor', 4): 6300,
    ('specialist', 1): 2000,
    ('specialist', 2): 4500,
    ('specialist', 3): 5400,
    ('specialist', 4): 6300,
    ('master', 1): 5175,
    ('master', 2): 6750,
}

# итоговые виды контроля; контрольная (test) к аттестации не относится
ATTESTATION_KINDS = ('exam', 'credit', 'coursework')
KIND_PRIORITY = {'exam': 3, 'coursework': 2, 'credit': 1}


def _rub(value):
    """«4 500» — числом с неразрывным пробелом для подписей."""
    return f'{int(value):,}'.replace(',', '\u00a0')


SOURCE_SHORT = 'приказ БГИТУ № 1021 от 29.06.2023'
SOURCE_TITLE = 'Приказ БГИТУ № 1021 от 29.06.2023 «О размерах государственных стипендий»'
SOURCE_URL = 'https://bgitu.ru/sveden/grants/'
PGAS_POSITION_URL = (
    'https://bgitu.ru/sveden/grants/documents/2025/'
    'Положение о ПГАС_2024.pdf'
)

STATUS_LABEL = {
    'yes': 'назначена',
    'wait': 'под вопросом',
    'unknown': 'нужно подтвердить',
    'no': 'не назначается',
}

# У строк-условий статус описывает не выплату, а выполнение критерия.
CHECK_STATUS_LABEL = {
    'yes': 'выполнено',
    'wait': 'проверить',
    'unknown': 'нужно подтвердить',
    'no': 'не выполнено',
}

STATUS_CLASS = {
    'yes': 'ov-badge--yes',
    'wait': 'ov-badge--wait',
    'unknown': 'ov-badge',
    'no': 'ov-badge--no',
}


def _money(value):
    return int(round(value or 0))


def attestation_grades(grades):
    """По одной итоговой оценке на дисциплину: экзамен > курсовая > зачёт.

    Контрольные отбрасываются: это текущая успеваемость, а не аттестация.
    """
    best = {}
    for grade in grades:
        if grade.kind not in ATTESTATION_KINDS:
            continue
        current = best.get(grade.course_id)
        if current is None or KIND_PRIORITY.get(grade.kind, 0) > KIND_PRIORITY.get(current.kind, 0):
            best[grade.course_id] = grade
    return list(best.values())


def grade_marks(grades):
    """Числовые оценки, зачёты и провалы по списку итоговых Grade."""
    numeric = [int(g.value) for g in grades if g.value in ('2', '3', '4', '5')]
    credits = sum(1 for g in grades if g.value == 'зачтено')
    fails = [g for g in grades if g.is_fail]
    return numeric, credits, fails


def academic_award(numeric, credits, fails):
    """ГАС по итогам аттестации.

    Приказ № 1021: база 2 430 ₽; «хорошо и отлично» — ×1,8 = 4 374 ₽;
    «отлично» — ×2,5 = 6 075 ₽. Тройка или «не зачтено» — не назначается.
    """
    if fails:
        return {
            'amount': 0,
            'status': 'no',
            'multiplier': None,
            'label': 'не назначается: есть задолженность',
            'reason': 'Есть «2» или «не зачтено» — стипендия по итогам '
                      'аттестации не назначается, пока долг не закрыт.',
        }
    if any(mark == 3 for mark in numeric):
        return {
            'amount': 0,
            'status': 'no',
            'multiplier': None,
            'label': 'не назначается: есть тройка',
            'reason': 'Хотя бы одна «3» в сессии лишает академической стипендии '
                      'до пересдачи.',
        }
    if not numeric and not credits:
        return {
            'amount': 0,
            'status': 'wait',
            'multiplier': None,
            'label': 'нет оценок за семестр',
            'reason': 'В сессии ещё нет итоговых оценок — размер определится '
                      'после аттестации.',
        }
    if not numeric:
        return {
            'amount': ACADEMIC_BASE,
            'status': 'yes',
            'multiplier': 1.0,
            'label': 'только зачёты — базовый размер',
            'reason': 'Зачёты без экзаменов: назначается минимальный размер.',
        }
    if all(mark == 5 for mark in numeric):
        amount, multiplier, label = ACADEMIC_EXCELLENT, 2.5, 'все «отлично» — коэффициент ×2,5'
    elif 4 in numeric and 5 in numeric:
        amount, multiplier, label = ACADEMIC_GOOD_EXCELLENT, 1.8, '«хорошо» и «отлично» — коэффициент ×1,8'
    else:
        amount, multiplier, label = ACADEMIC_BASE, 1.0, 'только «хорошо» — базовый размер'
    return {
        'amount': amount,
        'status': 'yes',
        'multiplier': multiplier,
        'label': label,
        'reason': f'{SOURCE_SHORT}: {_rub(ACADEMIC_BASE)} ₽ × {multiplier}',
    }


def pgas_extra(level, course):
    """Надбавка ПГАС по уровню образования и курсу; None — ставка не предусмотрена."""
    if not course:
        return None
    return PGAS_EXTRA.get((str(level or 'bachelor'), int(course)))


def social_boost_amount(course, *, full_time, academic_ok, level):
    """Повышенная социальная: 1–2 курс бакалавриата/специалитета, очная форма.

    Возвращает полную сумму повышенной ГСС (включая обычную социальную) или
    None, если выплата не положена по форме, курсу или успеваемости.
    """
    if not (full_time and academic_ok):
        return None
    if str(level or 'bachelor') not in ('bachelor', 'specialist'):
        return None
    if course not in (1, 2):
        return None
    return SOCIAL_BOOST


def social_boost_total(academic_amount, boost=SOCIAL_BOOST):
    """Сумма повышенной ГСС с учётом федерального минимума «ГАС + ГСС»."""
    return max(boost, SOCIAL_SUM_FLOOR_2026 - academic_amount)


@dataclass
class StipendRow:
    key: str
    title: str
    note: str
    amount: int
    status: str
    reason: str = ''
    toggle: bool = False
    checked: bool = False

    @property
    def status_label(self):
        return STATUS_LABEL.get(self.status, '')

    @property
    def status_class(self):
        return STATUS_CLASS.get(self.status, 'ov-badge')


@dataclass
class Check:
    title: str
    value: str
    status: str
    hint: str = ''

    @property
    def status_label(self):
        return CHECK_STATUS_LABEL.get(self.status, '')

    @property
    def status_class(self):
        return STATUS_CLASS.get(self.status, 'ov-badge')


@dataclass
class Tip:
    title: str
    action: str
    effect: str
    amount: int = 0
    status: str = 'wait'
    deadline: str = ''


@dataclass
class Forecast:
    is_student: bool = False
    semester: int | None = None
    semester_label: str = ''
    course: int | None = None
    form_label: str = ''
    average: float | None = None
    numeric_count: int = 0
    credits: int = 0
    debts: int = 0
    rows: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    tips: list = field(default_factory=list)
    total: int = 0
    potential: int = 0
    hint: str = ''
    rates: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    summary: str = ''
    form_status: str = 'unknown'


def rates_table():
    """Справочник ставок для блока «Основания и документы»."""
    return [
        {'title': 'Академическая, базовый размер', 'amount': ACADEMIC_BASE,
         'note': 'если в сессии есть «4» или только зачёты'},
        {'title': 'Академическая, «хорошо» и «отлично»', 'amount': ACADEMIC_GOOD_EXCELLENT,
         'note': 'коэффициент ×1,8'},
        {'title': 'Академическая, только «отлично»', 'amount': ACADEMIC_EXCELLENT,
         'note': 'коэффициент ×2,5'},
        {'title': 'Социальная', 'amount': SOCIAL,
         'note': 'при подтверждённом праве, справка из соцзащиты'},
        {'title': 'Повышенная социальная, 1–2 курс', 'amount': SOCIAL_BOOST,
         'note': 'включает социальную 3 650 ₽; нуждающимся с оценками «4» и «5»'},
        {'title': 'Повышенная социальная, один родитель-инвалид I гр.',
         'amount': SOCIAL_BOOST_SINGLE_PARENT, 'note': 'студентам до 20 лет'},
        {'title': 'Надбавка ПГАС, 1 курс', 'amount': PGAS_EXTRA[('bachelor', 1)],
         'note': '+2 000 ₽ к академической'},
        {'title': 'Надбавка ПГАС, 2 курс', 'amount': PGAS_EXTRA[('bachelor', 2)],
         'note': '+4 500 ₽ к академической'},
        {'title': 'Надбавка ПГАС, 3 курс', 'amount': PGAS_EXTRA[('bachelor', 3)],
         'note': '+5 400 ₽ к академической'},
        {'title': 'Надбавка ПГАС, 4 курс', 'amount': PGAS_EXTRA[('bachelor', 4)],
         'note': '+6 300 ₽ к академической'},
        {'title': 'Надбавка ПГАС, магистратура 1 курс', 'amount': PGAS_EXTRA[('master', 1)],
         'note': '+5 175 ₽ к академической'},
        {'title': 'Надбавка ПГАС, магистратура 2 курс', 'amount': PGAS_EXTRA[('master', 2)],
         'note': '+6 750 ₽ к академической'},
    ]


def sources():
    return [
        {'title': SOURCE_TITLE, 'url': SOURCE_URL},
        {'title': 'Положение о повышенных государственных академических стипендиях (ПГАС)',
         'url': PGAS_POSITION_URL},
        {'title': 'Приказ Минобрнауки России № 1663 от 27.12.2016 — порядок назначения стипендий',
         'url': SOURCE_URL},
        {'title': f'Письмо Минобрнауки № МН-11/57 — минимум суммы «академическая + '
                  f'повышенная социальная» для 1–2 курсов в 2026 году: '
                  f'{_rub(SOCIAL_SUM_FLOOR_2026)} ₽',
         'url': 'https://base.garant.ru/411718531/'},
    ]


def _semester_of(grades):
    semesters = [g.course.semester for g in grades if g.course.semester]
    return max(semesters) if semesters else None


def _semester_label(semester):
    if not semester:
        return ''
    return f'{semester} семестр'


def _semester_genitive(semester):
    """«3-го семестра» — для фразы «по итогам …»."""
    if not semester:
        return 'сессии'
    return f'{semester}-го семестра'


def _average(numeric):
    return round(sum(numeric) / len(numeric), 2) if numeric else None


def _tips(*, academic, course, numeric, fails, average, full_time, level):
    """Советы с эффектом в рублях; сортировка — по величине эффекта."""
    tips = []

    base = academic['amount']
    if fails or any(mark == 3 for mark in numeric):
        # после пересдачи ставка зависит от остальных оценок — диапазон честнее
        tips.append(Tip(
            title='Пересдать долг или тройку',
            action='Без закрытой сессии стипендия не назначается вообще. '
                   'Пересдача на «4» при остальных «5» даёт 4 374 ₽, на «5» — '
                   '6 075 ₽, при остальных «4» — 2 430 ₽.',
            effect='стипендия появится',
            amount=0,
            status='no',
        ))
    if average is not None and base and base < ACADEMIC_EXCELLENT:
        tips.append(Tip(
            title='Поднять сессию до «отлично»',
            action='Все пятёрки дают коэффициент ×2,5 вместо действующего. '
                   'Сумма — разница между 6 075 ₽ и текущей ставкой.',
            effect='+ к ставке',
            amount=ACADEMIC_EXCELLENT - base,
            status='yes',
        ))
    extra = pgas_extra(level, course)
    if full_time and extra and academic['status'] == 'yes':
        tips.append(Tip(
            title=f'Оформить ПГАС ({course} курс)',
            action='Надбавка назначается по одному основанию за учебный год. '
                   'Достаточно любого из списка ниже — два сразу не суммируются.',
            effect='надбавка к стипендии',
            amount=extra,
            status='wait',
            deadline='до 05.02 и 05.09',
        ))
        tips.append(Tip(
            title='Публикация, олимпиада или ГТО',
            action='Статья, доклад на конференции, призовое место олимпиады или '
                   'золотой знак ГТО — любое из этого уже основание для ПГАС.',
            effect='одно из оснований',
            amount=0,
            status='wait',
        ))
        tips.append(Tip(
            title='Общественная работа',
            action='Староста группы, профорг, систематическое волонтёрство — '
                   'отдельное основание ПГАС, заявку рассматривает комиссия.',
            effect='одно из оснований',
            amount=0,
            status='wait',
        ))
    boost = social_boost_amount(
        course, full_time=full_time, academic_ok=academic['status'] == 'yes', level=level,
    )
    if boost:
        tips.append(Tip(
            title='Повышенная социальная стипендия',
            action='Для 1–2 курса при праве на соцстипендию и оценках «4»/«5». '
                   'Заменяет обычную социальную и поднимает сумму до прожиточного минимума.',
            effect='заменяет академическую и социальную',
            amount=social_boost_total(base, boost),
            status='unknown',
        ))
    if full_time:
        tips.append(Tip(
            title='Социальная стипендия',
            action='Справка о признании нуждающимся из соцзащиты + заявление '
                   'в деканат. Назначается независимо от оценок.',
            effect='ежемесячно',
            amount=SOCIAL,
            status='unknown',
        ))
        tips.append(Tip(
            title='Не терять ПГАС',
            action='Пересдача по неуважительной причине и любая «3» в сессии '
                   'прекращают повышенную выплату с первого числа следующего месяца.',
            effect='сохранить выплату',
            amount=0,
            status='wait',
        ))
    tips.sort(key=lambda tip: tip.amount, reverse=True)
    return tips


def _checks(*, course, form_label, numeric, credits, debts, average, level, full_time):
    good_marks = bool(numeric) and all(mark >= 4 for mark in numeric)
    return [
        Check('Форма обучения', form_label or 'не указана',
              'yes' if full_time else ('unknown' if not form_label else 'no'),
              'стипендии назначаются только на очной форме'),
        Check('Основа обучения', 'нужно подтвердить', 'unknown',
              'бюджет или платно в профиле не хранится — уточните в деканате'),
        Check('Курс', f'{course} курс' if course else 'не указан',
              'unknown' if not course else ('yes' if pgas_extra(level, course) else 'wait'),
              'надбавка ПГАС есть не на всех курсах'),
        Check('Качество оценок',
              (f'средний {average}'.replace('.', ',') if average is not None else 'оценок нет'),
              'yes' if good_marks else ('no' if numeric else 'wait'),
              'стипендия положена без троек: «4» и «5»'),
        Check('Оценок «5»', str(numeric.count(5)),
              'yes' if numeric and numeric.count(5) == len(numeric) else 'wait',
              'все пятёрки дают коэффициент ×2,5'),
        Check('Оценок «4»', str(numeric.count(4)),
              'yes' if 4 in numeric and 5 in numeric else 'wait',
              'сочетание «4» и «5» даёт коэффициент ×1,8'),
        Check('Троек и двоек', str(sum(1 for m in numeric if m <= 3)),
              'yes' if not any(m <= 3 for m in numeric) else 'no',
              'одна тройка или долг лишает стипендии'),
        Check('Задолженности', str(debts), 'yes' if not debts else 'no',
              'долг закрывается пересдачей, потом стипендию назначают заново'),
        Check('Зачёты', str(credits), 'yes' if credits else 'wait',
              'зачёт — тоже итоговая оценка по дисциплине'),
        Check('ПГАС', 'нужно достижение и заявка',
              'unknown' if (full_time and pgas_extra(level, course)) else 'no',
              'не более 10% получающих академическую'),
    ]


def forecast(profile, grades):
    """Собрать прогноз стипендии из профиля и оценок студента."""
    grades = list(grades)
    attested = sorted(attestation_grades(grades), key=lambda g: (g.course.semester or 0))
    semester = _semester_of(attested)
    current = [g for g in attested if g.course.semester == semester] if semester else attested
    numeric, credits, _current_fails = grade_marks(current)
    # долг — по всем семестрам: незакрытая сессия блокирует стипендию
    all_fails = [g for g in attested if g.is_fail]
    course = profile.course
    level = str(profile.education_level or 'bachelor')
    form_label = profile.get_study_form_display() or ''
    full_time = profile.study_form == profile.FORM_FULL_TIME
    form_unknown = not profile.study_form
    average = _average(numeric)

    is_student = bool({'student', 'monitor'} & set(profile.role_codes or set()))

    academic = academic_award(numeric, credits, all_fails)
    if not full_time:
        academic = {
            'amount': 0,
            'status': 'unknown' if form_unknown else 'no',
            'multiplier': None,
            'label': ('форма обучения не указана' if form_unknown
                      else 'не назначается: не очная форма'),
            'reason': ('Заполните форму обучения в профиле — от неё зависит право '
                       'на стипендию.' if form_unknown else
                       'Государственные стипендии назначаются только студентам очной '
                       'формы за счёт бюджетных ассигнований.'),
        }

    extra = pgas_extra(level, course)
    academic_ok = academic['status'] == 'yes'
    if not full_time:
        pgas_status = 'unknown' if form_unknown else 'no'
    elif not extra:
        pgas_status = 'unknown' if not course else 'no'
    elif academic_ok:
        pgas_status = 'wait'
    else:
        pgas_status = 'no'

    rows = [
        StipendRow(
            key='academic',
            title='Государственная академическая',
            note=academic['label'],
            amount=academic['amount'],
            status=academic['status'],
            reason=academic['reason'],
            checked=True,
        ),
        StipendRow(
            key='pgas',
            title='ПГАС — надбавка за достижения',
            note=(f'+{_rub(extra)} ₽ на {course} курсе' if extra
                  else ('ставка для этого курса не предусмотрена' if course
                        else 'курс не указан')),
            amount=extra or 0,
            status=pgas_status,
            reason='Назначается при назначенной академической и подтверждённом '
                   'достижении; не более 10% получающих академическую. '
                   'Включается в итог по галочке.',
            toggle=True,
        ),
        StipendRow(
            key='social',
            title='Государственная социальная',
            note='при подтверждённом праве на соцподдержку; включается по галочке',
            amount=SOCIAL if full_time else 0,
            status='unknown' if (full_time or form_unknown) else 'no',
            reason='Нужна справка из органа соцзащиты и заявление в деканат.',
            toggle=True,
        ),
    ]
    boost = social_boost_amount(
        course, full_time=full_time, academic_ok=academic_ok, level=level,
    )
    if boost:
        boost_total = social_boost_total(academic['amount'], boost)
        rows.append(StipendRow(
            key='social_boost',
            title='Повышенная социальная',
            note=(f'не ниже {_rub(boost_total)} ₽: {_rub(SOCIAL_BOOST)} ₽ или минимум '
                  f'суммы с академической'),
            amount=boost_total,
            status='unknown',
            reason='Назначается вместо академической и социальной при праве на '
                   'соцстипендию: заменяющая выплата, в сумму не складывается.',
        ))

    total = academic['amount']
    potential = total
    if academic_ok and extra:
        potential += extra
    if full_time:
        potential += SOCIAL
    if boost:
        potential += social_boost_total(total, boost)

    if not full_time:
        summary = ('Форма обучения не указана — заполните её в профиле, иначе прогноз '
                   'невозможен.' if form_unknown else
                   'Государственные стипендии — только очная форма за счёт бюджета.')
    elif academic['status'] == 'no':
        summary = 'Стипендия по текущей успеваемости не назначается.'
    elif academic['status'] == 'wait':
        summary = 'Оценок за текущий семестр нет — прогноз появится после аттестации.'
    else:
        summary = f'По итогам {_semester_genitive(semester)} стипендия назначается.'

    hint_parts = []
    if academic['status'] == 'no':
        hint_parts.append('сначала закройте долг или пересдайте тройку')
    if academic_ok and extra:
        hint_parts.append(f'заявление на ПГАС даёт +{_rub(extra)} ₽ к стипендии')
    if boost:
        hint_parts.append('при праве на соцстипендию повышенная ставка заменяет обе выплаты')
    if form_unknown:
        hint_parts.append('форма обучения в профиле не заполнена')
    hint = '; '.join(hint_parts)
    hint = (hint[:1].upper() + hint[1:]) if hint else 'Все условия, которые дают стипендию, уже выполнены.'

    return Forecast(
        is_student=is_student,
        semester=semester,
        semester_label=_semester_label(semester),
        course=course,
        form_label=form_label,
        average=average,
        numeric_count=len(numeric),
        credits=credits,
        debts=len(all_fails),
        rows=rows,
        checks=_checks(
            course=course, form_label=form_label, numeric=numeric, credits=credits,
            debts=len(all_fails), average=average, level=level, full_time=full_time,
        ),
        tips=_tips(
            academic=academic, course=course, numeric=numeric, fails=all_fails,
            average=average, full_time=full_time, level=level,
        ),
        total=_money(total),
        potential=_money(potential),
        hint=hint,
        rates=rates_table(),
        sources=sources(),
        summary=summary,
        form_status='yes' if full_time else ('unknown' if form_unknown else 'no'),
    )
