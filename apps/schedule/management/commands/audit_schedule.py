"""Аудит расписания: все группы и целостность занятий относительно файлов.

    python manage.py audit_schedule                # только показать проблемы
    python manage.py audit_schedule --fix          # восстановить недостающие занятия
    python manage.py audit_schedule --fix --group ИСТ-201
"""
from django.core.management.base import BaseCommand

from apps.schedule.services import audit_schedule_sources, group_schedule_stats

WEEK_LABELS = {'all': 'каждую', 'odd': '1-я', 'even': '2-я'}


class Command(BaseCommand):
    help = 'Проверяет расписание всех групп и восстанавливает занятия, потерянные из источника.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--fix', action='store_true',
            help='Восстановить занятия, которых не хватает относительно файла источника.',
        )
        parser.add_argument(
            '--group', action='append', default=[], metavar='КОД',
            help='Ограничить проверку/починку одной или несколькими группами (можно повторять).',
        )

    def handle(self, *args, **options):
        groups = [code.strip().upper() for code in options['group'] if code.strip()]
        fix = options['fix']

        stats = group_schedule_stats()
        if groups:
            stats = [row for row in stats if row['code'] in groups]

        self.stdout.write('Группа\tЗанятий\tВидимых\tДни\tНедели')
        for row in stats:
            days = ', '.join(str(day) for day in row['days']) or '—'
            weeks = ', '.join(WEEK_LABELS.get(week) or week for week in row['weeks']) or '—'
            self.stdout.write(f"{row['code']}\t{row['count']}\t{row['visible']}\t{days}\t{weeks}")

        empty = [row['code'] for row in stats if not row['visible']]
        if empty:
            self.stdout.write(self.style.ERROR('Без занятий: ' + ', '.join(empty)))

        reports = audit_schedule_sources(fix=fix, groups=groups)
        problems = 0
        repaired_total = 0
        for report in reports:
            record = report['record']
            if report['error']:
                problems += 1
                self.stdout.write(self.style.ERROR(
                    f"Источник #{record.pk} «{record.original_name}»: {report['error']}"
                ))
                continue
            if not report['gaps']:
                continue
            problems += 1
            self.stdout.write(self.style.WARNING(
                f"Источник #{record.pk} «{record.original_name}»: "
                f"в файле {report['parsed_total']} занятий, в БД {report['stored_total']}"
            ))
            for code, gap in sorted(report['gaps'].items()):
                self.stdout.write(
                    f"  {code}: {gap['actual']} из {gap['expected']} (не хватает {gap['missing']})"
                )
            for code, count in sorted(report['repaired'].items()):
                repaired_total += count
                self.stdout.write(self.style.SUCCESS(f'  {code}: восстановлено {count}'))

        if repaired_total:
            self.stdout.write(self.style.SUCCESS(
                f'Восстановлено занятий: {repaired_total}. Счётчики источников обновлены.'
            ))
        if problems and not fix:
            self.stdout.write(self.style.WARNING(
                'Найдены расхождения. Запустите с --fix, чтобы восстановить занятия из файлов.'
            ))
        elif not problems:
            self.stdout.write(self.style.SUCCESS('Расхождений нет: все источники сходятся с файлами.'))
