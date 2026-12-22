# FlakyDetector

FlakyDetector ищет статические риски в Python-тестах без их запуска. Отдельный
плагин записывает, что произошло при выполнении pytest. Например, вызов HTTP
даёт повод проверить изоляцию теста. Успешный повтор подтверждает исход попытки.
Объяснение причины в обоих случаях требует дополнительных данных.

**Кандидат 0.3.0** · Artem Alimpiev · [English](README.md) ·
[Переход на 0.3.0](docs/ru/MIGRATION_0.3.0.md) · [Участие в проекте](CONTRIBUTING.md)

[Быстрый запуск](#быстрый-запуск) · [Руководство по интерфейсу](docs/ru/GUIDE.md) ·
[Повторный аудит](docs/ru/REVIEW.md) · [Документация в репозитории](docs/ru/index.md)

**Read the Docs** · [Русский](https://flakydetector.readthedocs.io/en/latest/ru/) ·
[English](https://flakydetector.readthedocs.io/en/latest/)

[![Пример разбора статического риска](assets/dashboard.png)](docs/ru/GUIDE.md)

В [пошаговом руководстве](docs/ru/GUIDE.md) разберите лишнее ожидание, затем
импортируйте [пример записи](docs/_static/receipt.jsonl) и сравните две попытки.
[Видеогид на YouTube с русскими субтитрами](https://youtu.be/lSdBZUM38Z0) · [Сборка документации](docs/ru/readthedocs.md)

## Дополнительные возможности

- [История CI](docs/ru/CI_HISTORY.md) объединяет успешные и неуспешные задания GitHub Actions.
  Отдельный эксперимент повторяет изменённые тесты в PR. Итоги JUnit из GitLab,
  Node.js и других систем хранятся отдельно от фаз pytest.
- [Фоновый расчёт](docs/ru/OPERATIONS.md) показывает стоимость повторов, долю первых
  и итоговых сбоев. Там же описаны рекомендации карантина, отзыв автоматических
  исключений и отдельный анализатор JavaScript и TypeScript с отчётом SARIF.
- [Уведомления и сборки](docs/ru/DELIVERY.md) описывает очередь для Jira и Slack
  и проверку происхождения ZIP, wheel, sdist и двух ведомостей компонентов.
- [Оценка качества](docs/ru/EVALUATION.md) охватывает независимую разметку, калибровку
  на отдельной выборке, парные запуски одобренных исправлений и поиск по проверенным случаям.

По умолчанию новые действия выключены. Эксперименты не заменяют полную регрессию.
Для оценки точности на реальных проектах ещё нужны независимые рецензии и данные других репозиториев.

## Быстрый запуск

Понадобятся Linux, uv, Python 3.12 или 3.13 и Node.js 22 от 22.12.
Выполните в корне свежей копии проекта.

```bash
uv sync --locked --extra api --extra dev --extra ml --extra github --extra docs
uv run --frozen flakydetector-serve --host 127.0.0.1 --port 8001 \
  --evidence-db "$HOME/.local/share/flakydetector/evidence-v4.db"
```

Откройте второй терминал в той же папке.

```bash
cd dashboard_frontend
npm ci --ignore-scripts
npm run dev
```

Интерфейс откроется по адресу `http://127.0.0.1:3000`, описание API доступно
по адресу `http://127.0.0.1:8001/api/docs`. Если порт 8001 занят, укажите
`--port 8012` для сервера и запустите интерфейс командой
`FLAKY_DEV_API_PORT=8012 npm run dev`. Порт 3000 должен быть свободен.

В шапке выберите русский или английский язык и светлую или тёмную тему.
Сообщения анализатора сохраняют язык оригинала. Перетащите один файл
`.py` до 1 МБ или архив `.zip` до 10 МБ с тестами и нужными `conftest.py`.
При неверном формате исправьте выбор. Для импорта журнала `.jsonl` есть
отдельное поле в разделе истории. Веб-сервис не выполняет загруженные тесты.

По умолчанию сервер скрывает исходники. Режим `--source-mode redacted`
разрешает запрос временного просмотра с маскированием. Оно может пропустить
чувствительные данные. Скачанные файлы останутся у получателя после истечения
доступа. Используйте один workspace на экземпляр сервера. Изолируйте независимые
проекты на уровне файловой системы и сети. См. [SECURITY.md](SECURITY.md).

## Запуск через Docker

```bash
export FLAKY_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build
```

Интерфейс и API доступны по адресу `http://127.0.0.1:8001`. Введите в интерфейсе
значение `FLAKY_API_TOKEN` из локального окружения. Храните его вне Git.
Compose включает авторизацию, публикует порт только на локальном адресе и использует
корневую файловую систему только для чтения. Для удалённого доступа нужны TLS и профиль
`shared`. Для разных доверенных групп разверните отдельные экземпляры.

## Отчёты, CI и базовая линия

```bash
uv run --frozen flakydetector . --isolated --format sarif --output artifacts/risks.sarif --fail-on high
uv run --frozen flakydetector . --changed-only --base-ref origin/main \
  --format markdown --output artifacts/risks.md --fail-on high
uv run --frozen flakydetector . --format html --output artifacts/report.html --fail-on none
uv run --frozen flakydetector . --format junit --output artifacts/static.xml --fail-on none
```

Код 0 означает прохождение проверки, 1 означает нарушение порога риска,
2 означает ошибку или неполные данные. Порог `none` сохраняет ошибку 2.
SARIF, HTML, Markdown и JUnit XML исключают исходники. В JUnit записываются
результаты статической проверки. Имена файлов и идентификаторы тестов могут
содержать чувствительные данные.

Для сравнения с веткой загрузите её историю. Без `--base-ref` команда
`--changed-only` сравнивает рабочую копию с HEAD, включая новые файлы.
Для изменений только в тестах сохраняется контекст родительских фикстур.
Изменение общей фикстуры, другого файла, удаление или пустой список изменений
запускают полный анализ выбранной области. Недоступная ревизия даёт код 2.

В JSON поле `scan_scope` содержит запрошенный и фактический режим, исходное
число файлов и ревизии Git. Частичный отчёт не подходит для проверки всего
проекта. При его использовании для полной проверки CI вернёт код 2.

Старые baseline нужно пересоздать с версией отпечатка 2 и набором правил 3.3.0.
Для каждой находки обязательны актуальные версии правила и отпечатка.
Сначала проверьте базовую ревизию и запустите в ней анализатор 0.3.0.
Для сравнения используйте ту же область и полный SHA доверенной базы.
С режимом `--changed-only` базовые линии несовместимы.

```bash
flakydetector . --write-baseline /tmp/base.json --revision "$(git rev-parse HEAD)" \
  --accepted-by reviewer --fail-on none
# В проверяемой ветке задайте BASE_SHA равным SHA доверенной базы.
flakydetector . --baseline /tmp/base.json --baseline-revision "$BASE_SHA" --new-only
```

См. [GitHub Action](docs/ru/SARIF_ACTION.md), [GitLab CI](.gitlab-ci.yml),
[pre-commit](.pre-commit-hooks.yaml) и [пример локального правила](docs/ru/MIGRATION_0.3.0.md).
Пользовательские правила подключаются в доверенном Python-процессе.

## Запись и просмотр запусков

Запускайте pytest только на тестах, которые разрешено выполнять. Идентификаторы
окружения, образа и seed описывают условия. За воспроизведение этих условий
отвечает владелец тестового стенда.

```bash
uv run --frozen pytest tests/unit --flaky-trail --flaky-trail-db=/tmp/events.db \
  --flaky-trail-repo owner/project --flaky-trail-workspace local \
  --flaky-trail-env controlled-services-v1 --flaky-trail-image runner-image-v1 \
  --flaky-trail-seed-id fixed-seeds-v1
uv run --frozen flakydetector-evidence --db /tmp/events.db --repo owner/project report --output /tmp/report.json
uv run --frozen flakydetector-evidence --db /tmp/events.db --repo owner/project export --output /tmp/events.jsonl
uv run --frozen flakydetector-evidence --db /tmp/events.db --repo owner/project rollup --limit 90
```

Для отдельного запуска добавьте `report --run-id RUN_ID`. В сводке по дням UTC
учитываются повторные вызовы, отдельно от частоты ошибок первой попытки.
Если при очистке истории удалили первую попытку, повтор не попадёт в расчёт
частоты ошибок первых попыток. При отсутствии данных проверка порога вернёт 2.
Для предыдущей страницы передайте значение `next_cursor` в `--cursor`.
Управление карантином доступно на всех страницах сводки.
Полный повторный анализ ограничен 10 000 событий и 4 МБ. Крупные журналы
переносите через `export` и `ingest`. Если политика требует статического
порога, к `report --policy policy.json` приложите доверенный JSON через
`--analysis static.json`. Без него результат будет неопределённым с кодом 2.

Перед удалением старых событий сделайте резервную копию. Следующая команда
удаляет события старше 30 дней только для `local` и `owner/project`.
Для старого журнала, карантина и резервных копий применяются отдельные сроки.

```bash
uv run --frozen flakydetector-evidence --db /tmp/events.db --workspace local \
  --repo owner/project prune --retention-days 30
```

## Архитектура и ограничения

```mermaid
flowchart LR
  A[Файл или ZIP] --> B[Статический анализ AST]
  B --> C[Находки]
  P[Запуск pytest] --> E[(События SQLite)]
  E --> M[Мониторы и сводки]
  C --> D[Отдельные вкладки и правила CI]
  M --> D
  D --> H[Гипотезы для проверки]
```

`no_known_risk` означает отсутствие известных сигналов в проверенной области.
Стабильность теста этим не установлена. Динамические фикстуры, подмены и
непрямые вызовы могут остаться незамеченными. Повторные попытки зависимы.
[Метрики 24 правил](docs/ru/RULE_METRICS.md) получены на 108 синтетических примерах
разработки. Они не дают оценки точности на независимых проектах.

Обновляйте обе части приложения вместе. После перезапуска проверьте версию
0.3.0 в шапке, `/health` и OpenAPI. Схемы анализа и признаков сохраняют
номер 3.0.0. Для обучения соберите новые наблюдения с версией 4 сведений об
условиях запуска и проверьте их по [протоколу](docs/ru/BENCHMARK.md). Старые
журналы остаются доступны для чтения. В них разные seed, образы и условия
эксперимента могли попасть в одну группу.

## Проверка сборки

Используйте один ZIP для обеих версий Python. CI собирает документацию на английском и
русском, проверяет локальные ссылки, покрытие кода и зависимости. Отдельно создаются
две ведомости CycloneDX. Для прокси с собственным сертификатом см.
[настройку сборки](docs/ru/MIGRATION_0.3.0.md).

```bash
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen pyright
uv run --frozen pytest -q --cov=flakydetector
uv run --frozen python scripts/validate_sarif.py
(cd dashboard_frontend && REQUIRE_RENDER_TESTS=1 npm test && npm run build)
python scripts/build_release.py --output artifacts/flakydetector-0.3.0.zip
python scripts/check_release.py artifacts/flakydetector-0.3.0.zip
python scripts/verify_release.py artifacts/flakydetector-0.3.0.zip \
  --output artifacts/verification --python 3.12
```

Для Python 3.13 повторите последнюю команду с отдельной выходной папкой и
`--python 3.13`. Отдельная матрица запускает pytest с xdist и rerunfailures без пропусков.
Проверка SARIF использует официальную схему OASIS и сверяет её хеш. Для автономной
проверки укажите локальную копию через `--schema`. Загрузку в Code Scanning проверяйте
отдельно. Архивные отчёты относятся только к указанным в них ревизиям.

[Матрица возможностей](docs/ru/CAPABILITY_MATRIX.md) · [Исторический аудит](docs/ru/AUDIT.md) ·
[Участие в проекте](CONTRIBUTING.md) · [История изменений](CHANGELOG.md)
