# Сборка и публикация документации

Документация использует Sphinx, разметку MyST Markdown и тему Furo. Версия
читается из `pyproject.toml` без импорта приложения и загрузки ML-модели.
Предупреждения сборки и неразрешённые внутренние ссылки считаются ошибками.

## Один проект и два языка

[Английская документация](https://flakydetector.readthedocs.io/en/latest/) остаётся по прежнему адресу.
[Русская документация](https://flakydetector.readthedocs.io/en/latest/ru/) собирается внутри той же версии.
Ссылка в верхней части страницы ведёт на ту же статью на другом языке, в том числе в архиве.
У каждой версии своё оглавление и собственный поисковый индекс. Относительные адреса работают
в предпросмотре PR и в распакованном HTML-архиве. Субтитры и файл примера общие для обоих языков. На сайте доступно пошаговое руководство, а для локальной копии можно включить видеоплеер.

Read the Docs сначала запускает английскую сборку. Затем `post_build` из
`.readthedocs.yaml` собирает `docs/ru` в `$READTHEDOCS_OUTPUT/html/ru` в том же окружении.
Для такой схемы достаточно одного проекта. Для отдельного адреса `/ru/latest/`
понадобится связанный проект перевода Read the Docs.

## Локальная сборка

В корне репозитория с Python 3.12 или 3.13 и uv выполните команды в указанном порядке.

```bash
uv sync --locked --no-dev --extra docs
uv run --frozen python -m sphinx -n -W --keep-going -b html docs docs/_build/html
uv run --frozen python -m sphinx -n -W --keep-going -b html docs/ru docs/_build/html/ru
uv run --frozen python scripts/check_docs_links.py docs/_build/html
```

Для воспроизведения установки Read the Docs используйте отдельное окружение.
Приложение в него не устанавливается.

```bash
RTD_VENV="$(mktemp -d)/venv"
python3.12 -m venv "$RTD_VENV"
"$RTD_VENV/bin/python" -m pip install -r docs/requirements.txt
"$RTD_VENV/bin/python" -m sphinx -n -W --keep-going -b html docs docs/_build/rtd
"$RTD_VENV/bin/python" -m sphinx -n -W --keep-going -b html docs/ru docs/_build/rtd/ru
```

После локальной проверки откройте журнал сборки на сервере. Сверьте подключение
репозитория, ветку, версию и идентификатор исходного коммита.

## Видео в локальной копии

Добавьте `-A local_video=1` к обеим командам Sphinx, скопируйте отдельный MP4
в `docs/_build/html/_static/guide.mp4` и запустите проверку ссылок. Для
перемотки и смены субтитров откройте собранные страницы через локальный
HTTP-сервер с поддержкой запросов диапазона байтов. Обычная сборка
Read the Docs не зависит от видеохостинга.

## Воспроизводимые зависимости

`docs/requirements.txt` содержит версии и хеши основных зависимостей и группы
`docs` из `uv.lock` без локального пакета. Включены Sphinx, MyST, Furo и их зависимости.
Сервер, ML, RAG, LLM, API и сборка интерфейса для этого не нужны.
Read the Docs устанавливает пакеты через `python.install`.

После целевого обновления файла зависимостей повторите экспорт.

```bash
uv export --locked --no-dev --extra docs --no-emit-project --no-annotate \
  --no-header --format requirements-txt > /tmp/flakydetector-docs-requirements.txt
```

Замените сгенерированные записи, сохранив комментарий в начале и `--require-hashes`.
Повторите проверки. Сохраните изменения файла блокировки и экспорта одним коммитом.
Версии отдельных пакетов вручную не редактируйте.

## Настройки Read the Docs

Используйте существующий проект `Artem7898/flakydetector`. Если он ещё не подключён,
добавьте репозиторий один раз через панель Read the Docs Community.

| Настройка | Значение |
|---|---|
| Репозиторий | `https://github.com/Artem7898/flakydetector` |
| Основная ветка | `main` |
| Версия по умолчанию | `latest` |
| Конфигурация | `.readthedocs.yaml` в корне репозитория |
| Python и ОС | Python 3.12 и Ubuntu 24.04 |
| Конфигурация Sphinx | `docs/conf.py` и `docs/ru/conf.py` |
| Сборки PR | Включить после подключения GitHub |

Для автоматических сборок используйте официальную интеграцию GitHub.
Задание `CI gate` проверяет артефакты. За публикацию отвечает отдельная сборка Read the Docs.

Ветка `master` и PR №5 предшествуют изменениям 0.2.1rc1. Новые изменения начинайте от `main`.
После проверки замены можно отдельно закрыть устаревший запрос со ссылкой на новый.
Для исправления документации не нужно удалять ветки или переписывать историю.

## Выбор версии

При удалении GitHub Release тег Git сохраняется. Сторонний тег `v1.0.0` может оставаться
в репозитории, и Read the Docs может выбрать его для `stable`. Проверьте идентификатор.
До выхода запланированной стабильной версии оставьте `latest` на ветке `main` версией
по умолчанию. В рамках настройки документации теги и опубликованные версии не удаляются.

## Диагностика

`verify_release.py` устанавливает закреплённую группу `docs` и собирает оба языка из
проверяемого ZIP на каждой версии Python в CI. Ошибка блокирует `CI gate`.
Добавляйте парные страницы и ссылки в оба оглавления. Для трёх прежних русских адресов
сохранены перенаправления. Журналы и файл зависимостей исключены из списка страниц.
Исходные архивные журналы не меняются.

При ошибке на хостинге проверьте команду, коммит, идентификатор версии и путь
к YAML в журнале сборки. При ожидающей проверке GitHub исключите конфликты слияния
и отключённую интеграцию.

## Официальные материалы

- [Конфигурация Read the Docs](https://docs.readthedocs.com/platform/stable/config-file/v2.html)
- [Добавление проекта](https://docs.readthedocs.com/platform/stable/intro/add-project.html)
- [Сборки PR](https://docs.readthedocs.com/platform/stable/guides/pull-requests.html)
- [Выбор версии](https://docs.readthedocs.com/platform/stable/versions.html)
- [Оглавление Sphinx](https://www.sphinx-doc.org/en/master/usage/restructuredtext/directives.html#table-of-contents)
