#!/usr/bin/env bash
# Синхронизация ветки с GitHub без gh CLI: commit -> push -> PR -> (--merge) squash.
#
#   scripts/github_pr.sh                          закоммитить изменения, запушить текущую ветку,
#                                                 создать PR в main (или переиспользовать открытый)
#   scripts/github_pr.sh --merge                  то же + squash-merge и проверка mergedAt
#   scripts/github_pr.sh --branch feature/x -m "feat: ..." [--merge]
#   scripts/github_pr.sh --dry-run                только показать план, без commit/push/API
#
# Токен берётся из `git credential fill` (password для github.com) и никогда не печатается.
# Код возврата: 0 — успех, 1 — ошибка, 2 — неверные аргументы.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

BRANCH=""
MESSAGE=""
DO_MERGE=0
DRY_RUN=0
BASE="${BASE_BRANCH:-main}"

usage() {
    cat <<'EOF'
Использование: scripts/github_pr.sh [опции]

  --branch NAME    ветка для коммита/пуша/PR (по умолчанию текущая;
                   при отсутствии создаётся от текущей)
  -m, --message S  сообщение коммита и заголовок PR
  --merge          после создания PR выполнить squash-merge и проверить mergedAt
  -n, --dry-run    показать план без commit, push и запросов к GitHub API
  -h, --help       эта справка

Базовая ветка PR: main (переопределяется BASE_BRANCH).
EOF
}

die() {
    echo "Ошибка: $*" >&2
    exit 1
}

die_usage() {
    echo "Ошибка: $*" >&2
    echo "Справка: scripts/github_pr.sh --help" >&2
    exit 2
}

while [ $# -gt 0 ]; do
    case "$1" in
        --branch)
            [ $# -ge 2 ] || die_usage "--branch требует значение"
            [ -n "$2" ] || die_usage "--branch не может быть пустым"
            BRANCH="$2"
            shift 2
            ;;
        --branch=*)
            BRANCH="${1#*=}"
            [ -n "$BRANCH" ] || die_usage "--branch не может быть пустым"
            shift
            ;;
        -m|--message)
            [ $# -ge 2 ] || die_usage "$1 требует значение"
            MESSAGE="$2"
            shift 2
            ;;
        --message=*)
            MESSAGE="${1#*=}"
            shift
            ;;
        --merge)
            DO_MERGE=1
            shift
            ;;
        -n|--dry-run)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            die_usage "неизвестный аргумент: $1"
            ;;
    esac
done

git rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "это не git-репозиторий: $ROOT"

REMOTE_URL="$(git remote get-url origin 2>/dev/null || true)"
[ -n "$REMOTE_URL" ] || die "не найден remote origin"

case "$REMOTE_URL" in
    git@github.com:*) SLUG="${REMOTE_URL#git@github.com:}" ;;
    ssh://git@github.com/*) SLUG="${REMOTE_URL#ssh://git@github.com/}" ;;
    https://github.com/*) SLUG="${REMOTE_URL#https://github.com/}" ;;
    http://github.com/*) SLUG="${REMOTE_URL#http://github.com/}" ;;
    *) die "remote origin не похож на GitHub: $REMOTE_URL" ;;
esac
SLUG="${SLUG%.git}"
SLUG="${SLUG%/}"
OWNER="${SLUG%%/*}"
REPO="${SLUG#*/}"
if [ -z "$OWNER" ] || [ -z "$REPO" ] || [ "$OWNER" = "$SLUG" ]; then
    die "не удалось разобрать owner/repo из $REMOTE_URL"
fi

CURRENT="$(git symbolic-ref --quiet --short HEAD || true)"
if [ -z "$CURRENT" ] && [ -z "$BRANCH" ]; then
    die "detached HEAD — укажите ветку через --branch"
fi
TARGET="${BRANCH:-$CURRENT}"
git check-ref-format --branch "$TARGET" >/dev/null 2>&1 || die "недопустимое имя ветки: $TARGET"
[ "$TARGET" != "$BASE" ] || die "PR из $BASE в $BASE невозможен — создайте рабочую ветку (--branch)"

PYTHON_BIN="${GH_PYTHON:-python3}"
python_api_ok() {
    "$1" - <<'PY' >/dev/null 2>&1
import urllib.request
urllib.request.urlopen('https://api.github.com', timeout=8).read(1)
PY
}
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1 || ! python_api_ok "$PYTHON_BIN"; then
    for candidate in "$ROOT/.venv/bin/python" "$HOME/Hermes/venvs/bgitu/bin/python" python3.11; do
        case "$candidate" in
            */*) [ -x "$candidate" ] || continue ;;
            *) command -v "$candidate" >/dev/null 2>&1 || continue ;;
        esac
        if python_api_ok "$candidate"; then
            PYTHON_BIN="$candidate"
            break
        fi
    done
fi
command -v "$PYTHON_BIN" >/dev/null 2>&1 || die "не найден python с рабочими SSL-сертификатами (нужен для GitHub API; задайте GH_PYTHON)"

if [ -z "$MESSAGE" ]; then
    MESSAGE="chore: синхронизация $(date '+%Y-%m-%d %H:%M')"
fi

if [ "$TARGET" = "$CURRENT" ]; then
    BRANCH_STATE="текущая ветка"
elif git show-ref --verify --quiet "refs/heads/$TARGET"; then
    BRANCH_STATE="существует локально — будет переключение"
elif git show-ref --verify --quiet "refs/remotes/origin/$TARGET"; then
    BRANCH_STATE="есть на origin — будет создана локальная tracking-ветка"
else
    BRANCH_STATE="будет создана от ${CURRENT:-HEAD}"
fi

CHANGES="$(git status --porcelain | wc -l | tr -d ' ')"

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] Изменений не будет, GitHub API не вызывается, токен не запрашивается."
    echo "Репозиторий: $OWNER/$REPO"
    echo "Ветка:       ${CURRENT:-detached HEAD} -> $TARGET ($BRANCH_STATE)"
    echo "База PR:     $BASE"
    echo "Коммит:      $MESSAGE"
    if [ "$CHANGES" -gt 0 ]; then
        echo "Изменения:   $CHANGES файл(ов) — будут добавлены через git add -A"
    else
        echo "Изменения:   нет, коммит не потребуется"
    fi
    echo "План:"
    if [ "$TARGET" != "$CURRENT" ]; then
        echo "  - переключиться/создать ветку $TARGET"
    fi
    echo "  - git add -A && git commit (если есть изменения)"
    echo "  - git push --set-upstream origin $TARGET"
    echo "  - GitHub API: найти открытый PR $TARGET -> $BASE или создать новый"
    if [ "$DO_MERGE" -eq 1 ]; then
        echo "  - squash-merge PR и проверка state/mergedAt через API"
    else
        echo "  - показать state/URL PR (без merge)"
    fi
    exit 0
fi

if [ "$TARGET" != "$CURRENT" ]; then
    if git show-ref --verify --quiet "refs/heads/$TARGET"; then
        echo "Переключаюсь на ветку $TARGET"
        git switch "$TARGET"
    elif git show-ref --verify --quiet "refs/remotes/origin/$TARGET"; then
        echo "Создаю tracking-ветку $TARGET от origin/$TARGET"
        git switch -c "$TARGET" --track "origin/$TARGET"
    else
        echo "Создаю ветку $TARGET от ${CURRENT:-HEAD}"
        git switch -c "$TARGET"
    fi
fi

if [ -n "$(git status --porcelain)" ]; then
    [ -n "$(git config user.email || true)" ] || die "не настроен git user.email — commit невозможен"
    git add -A
    if git diff --cached --quiet; then
        echo "Нечего коммитить: изменения только в игнорируемых файлах."
    else
        echo "Коммичу изменения: $MESSAGE"
        git commit -m "$MESSAGE"
    fi
else
    echo "Рабочее дерево чистое — коммит не нужен."
fi

echo "Пушу ветку $TARGET в origin..."
git push --set-upstream origin "$TARGET"

echo "Синхронизирую PR через GitHub API..."
PR_TITLE="${MESSAGE%%$'\n'*}"
GH_OWNER="$OWNER" \
GH_REPO="$REPO" \
GH_BRANCH="$TARGET" \
GH_BASE="$BASE" \
GH_TITLE="$PR_TITLE" \
GH_MERGE="$DO_MERGE" \
"$PYTHON_BIN" - <<'PY'
"""Создание/поиск PR, опциональный squash-merge и проверка результата."""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

OWNER = os.environ["GH_OWNER"]
REPO = os.environ["GH_REPO"]
SLUG = f"{OWNER}/{REPO}"
BRANCH = os.environ["GH_BRANCH"]
BASE = os.environ["GH_BASE"]
TITLE = os.environ["GH_TITLE"][:250]
MERGE = os.environ.get("GH_MERGE") == "1"
API = "https://api.github.com"


def fail(message):
    print(f"Ошибка: {message}", file=sys.stderr)
    raise SystemExit(1)


def read_token():
    """Берёт password из git credential fill. Ничего из вывода не печатает."""
    try:
        proc = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            text=True,
            capture_output=True,
            timeout=30,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        fail(f"git credential fill не сработал: {type(exc).__name__}")
    if proc.returncode != 0:
        fail("git credential fill завершился с ошибкой — проверьте токен для github.com в keychain")
    for line in proc.stdout.splitlines():
        if line.startswith("password="):
            token = line[len("password="):].strip()
            if token:
                return token
    fail("в git credential fill нет password для github.com — добавьте PAT в keychain")


TOKEN = read_token()


def api(method, path, payload=None):
    """Возвращает (http_status, json_dict/list)."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(API + path, data=data, method=method)
    request.add_header("Authorization", f"Bearer {TOKEN}")
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("X-GitHub-Api-Version", "2022-11-28")
    request.add_header("User-Agent", "bgitu-github-pr-script")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8", "replace")
            return response.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {"message": raw[:300]}
        return exc.code, body
    except urllib.error.URLError as exc:
        fail(f"нет связи с api.github.com: {exc.reason}")


def api_ok(method, path, payload=None):
    status, body = api(method, path, payload)
    if status not in (200, 201):
        message = body.get("message", f"HTTP {status}") if isinstance(body, dict) else f"HTTP {status}"
        fail(f"GitHub API {method} {path}: {message}")
    return body


def find_open_pr():
    query = urllib.parse.urlencode({"head": f"{OWNER}:{BRANCH}", "state": "open", "per_page": 10})
    pulls = api_ok("GET", f"/repos/{SLUG}/pulls?{query}")
    return pulls[0] if pulls else None


def main():
    pull = find_open_pr()
    if pull:
        number = pull["number"]
        print(f"Открытый PR уже есть: #{number} {pull.get('html_url', '')}")
    else:
        status, body = api(
            "POST",
            f"/repos/{SLUG}/pulls",
            {
                "title": TITLE,
                "head": BRANCH,
                "base": BASE,
                "body": f"Автоматическая синхронизация ветки `{BRANCH}`.",
            },
        )
        if status == 422:
            # Гонка или PR уже создан: пробуем переиспользовать открытый.
            pull = find_open_pr()
            if pull:
                number = pull["number"]
                print(f"PR уже существует: #{number} {pull.get('html_url', '')}")
            else:
                fail(f"не удалось создать PR: {body.get('message', 'HTTP 422')}")
        elif status not in (200, 201):
            fail(f"не удалось создать PR: {body.get('message', f'HTTP {status}')}")
        else:
            pull = body
            number = pull["number"]
            print(f"Создан PR #{number}: {pull.get('html_url', '')}")

    if MERGE:
        status, result = api(
            "PUT",
            f"/repos/{SLUG}/pulls/{number}/merge",
            {"merge_method": "squash"},
        )
        if status != 200 or not result.get("merged"):
            fail(f"merge не выполнен: {result.get('message', f'HTTP {status}')}")
        sha = str(result.get("sha", ""))[:10]
        print(f"Squash-merge выполнен: {sha}")

    # Проверка фактического состояния через API (после merge — с короткими повторами).
    attempts = 5 if MERGE else 1
    pull = {}
    status = 0
    for attempt in range(attempts):
        status, pull = api("GET", f"/repos/{SLUG}/pulls/{number}")
        if status == 200 and (not MERGE or pull.get("merged_at")):
            break
        if attempt + 1 < attempts:
            time.sleep(2)
    if status != 200:
        fail(f"не удалось прочитать PR #{number}: HTTP {status}")

    state = pull.get("state")
    merged_at = pull.get("merged_at")
    print(f"PR #{number}: state={state} merged={pull.get('merged')} merged_at={merged_at}")
    print(f"URL: {pull.get('html_url', '')}")

    if MERGE:
        if state != "closed" or not merged_at:
            fail("проверка после merge не пройдена: PR не closed или merged_at пуст")
        print("Проверка: PR смержен (merged_at заполнен).")
    else:
        if state != "open":
            fail(f"проверка не пройдена: PR в состоянии {state}, ожидался open")
        print("Проверка: PR открыт и готов к review/merge.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 — не показываем traceback с внутренними деталями
        print(f"Ошибка: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
PY
