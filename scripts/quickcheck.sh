#!/usr/bin/env bash
# Быстрые проверки ЛК БГИТУ.
#
#   scripts/quickcheck.sh          полный прогон: check + smoke + тесты (--keepdb)
#   scripts/quickcheck.sh --fast   только check + smoke (без тестов)
#
# Окружение:
#   LK_VENV              venv с Django (по умолчанию ~/Hermes/venvs/bgitu)
#   QUICKCHECK_SETTINGS  settings-модуль (по умолчанию config.settings.dev)
#   SMOKE_PASSWORD       пароль демо-ролей (по умолчанию demo12345)
#
# Код возврата: 0 — всё прошло, 1 — ошибка проверок, 2 — ошибка запуска.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

usage() {
    cat <<'EOF'
Использование: scripts/quickcheck.sh [--fast]

  --fast   только manage.py check и smoke-обход ролей, без тестов
  -h       эта справка

Полный режим дополнительно запускает manage.py test --keepdb --noinput.
EOF
}

FAST=0
for arg in "$@"; do
    case "$arg" in
        --fast) FAST=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Неизвестный аргумент: $arg (см. --help)" >&2; exit 2 ;;
    esac
done

VENV="${LK_VENV:-$HOME/Hermes/venvs/bgitu}"
PY=""
for candidate in "$VENV/bin/python" "$ROOT/.venv/bin/python" python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import django' >/dev/null 2>&1; then
        PY="$candidate"
        break
    fi
done
if [ -z "$PY" ]; then
    echo "Не найден Python с Django. Задайте LK_VENV=/путь/к/venv" >&2
    exit 2
fi

export PYTHONPATH="$ROOT"
export DJANGO_SETTINGS_MODULE="${QUICKCHECK_SETTINGS:-config.settings.dev}"

STARTED=$SECONDS

printf '\n== Django check (%s) ==\n' "$DJANGO_SETTINGS_MODULE"
"$PY" manage.py check

printf '\n== Smoke: роли и ключевые страницы ==\n'
"$PY" - <<'PY'
"""Smoke-обход ключевых страниц под демо-ролями через Django test client."""
import os
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

import logging  # noqa: E402

# Ожидаемые 403 не должны печатать traceback в краткий вывод.
logging.getLogger("django.request").setLevel(logging.CRITICAL)

from django.test import Client  # noqa: E402

PASSWORD = os.environ.get("SMOKE_PASSWORD", "demo12345")

# Страницы, доступные любой авторизованной роли.
COMMON = [
    "/",
    "/search/?q=test",
    "/cabinet/",
    "/cabinet/grades/",
    "/cabinet/stipendia/",
    "/cabinet/profile/",
    "/cabinet/profile/edit/",
    "/cabinet/profile/contacts/",
    "/cabinet/profile/security/",
    "/schedule/",
    "/schedule/fragment/",
    "/courses/",
    "/works/",
    "/roles/",
]

# Дополнительные страницы: (URL, допустимые коды ответа).
ROLE_EXTRA = {
    "student": [
        ("/manage/students/", {403}),
        ("/plan/import/", {403}),
        ("/schedule/import/", {403}),
        ("/admin/", {302, 403}),
    ],
    "teacher": [
        ("/manage/students/", {403}),
        ("/plan/import/", {403}),
        ("/schedule/import/", {403}),
        ("/admin/", {302, 403}),
    ],
    "dean": [
        ("/manage/students/", {200}),
        ("/plan/import/", {200, 302}),
        ("/schedule/import/", {200}),
        ("/admin/", {302, 403}),
    ],
    "admin": [
        ("/manage/students/", {200}),
        ("/plan/import/", {200, 302}),
        ("/schedule/import/", {200}),
        ("/admin/", {200}),
    ],
    "developer": [
        ("/manage/students/", {200}),
        ("/plan/import/", {200, 302}),
        ("/schedule/import/", {200}),
        ("/admin/", {200}),
    ],
}

BAD_MARKERS = (
    "TemplateSyntaxError",
    "django.template.exceptions",
    "Traceback (most recent call last)",
)


def check_page(client, url, allowed):
    """Возвращает текст ошибки или None."""
    try:
        response = client.get(url)
    except Exception as exc:  # noqa: BLE001 — smoke должен пережить любую ошибку страницы
        return f"{url} -> исключение {type(exc).__name__}: {exc}"
    if response.status_code not in allowed:
        expected = "/".join(str(code) for code in sorted(allowed))
        return f"{url} -> {response.status_code} (ожидалось {expected})"
    if response.status_code == 200:
        body = response.content.decode("utf-8", "ignore")
        for marker in BAD_MARKERS:
            if marker in body:
                return f"{url} -> в HTML найдено «{marker}»"
    return None


def main():
    failures = []
    for role, extra in ROLE_EXTRA.items():
        client = Client()
        if not client.login(username=role, password=PASSWORD):
            failures.append(f"{role}: не удалось войти (пароль {PASSWORD})")
            print(f"{role:<10} ВХОД НЕ УДАЛСЯ")
            continue

        role_failures = []
        for url in COMMON:
            problem = check_page(client, url, {200})
            if problem:
                role_failures.append(problem)
        for url, allowed in extra:
            problem = check_page(client, url, allowed)
            if problem:
                role_failures.append(problem)

        if role_failures:
            failures.extend(f"{role}: {item}" for item in role_failures)
            print(f"{role:<10} ошибок: {len(role_failures)}")
            for item in role_failures:
                print(f"           - {item}")
        else:
            print(f"{role:<10} ok ({len(COMMON) + len(extra)} стр.)")

    # Неавторизованный пользователь не должен попадать в кабинет.
    anonymous = Client()
    response = anonymous.get("/cabinet/")
    location = response.headers.get("Location", "")
    if response.status_code != 302 or "/login/" not in location:
        failures.append(
            f"anonymous /cabinet/ -> {response.status_code} {location or ''} "
            "(ожидался редирект на /login/)"
        )

    if failures:
        print(f"\nSmoke: ПРОБЛЕМЫ ({len(failures)})")
        for item in failures:
            print(f" - {item}")
        return 1

    print(f"\nSmoke: OK — {len(ROLE_EXTRA)} ролей, все ключевые страницы доступны")
    return 0


if __name__ == "__main__":
    sys.exit(main())
PY

if [ "$FAST" -eq 0 ]; then
    printf '\n== Тесты Django (--keepdb) ==\n'
    "$PY" manage.py test --keepdb --noinput
fi

printf '\nOK: %s за %d с.\n' "$([ "$FAST" -eq 1 ] && echo 'check + smoke' || echo 'полный прогон')" "$((SECONDS - STARTED))"
