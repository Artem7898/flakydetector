# Документация FlakyDetector

**{{ release }}** · Linux · Python 3.12 и 3.13

[Посмотрите видеогид](GUIDE.md) или [начните с командной строки](MIGRATION_0.3.0.md).
Ссылка **English** вверху откроет эту же страницу по-английски. Поиск работает на выбранном языке.

## С чего начать

| Задача | Руководство |
| --- | --- |
| Проверить тест на Python без запуска | [Практический пример](GUIDE.md) и [каталог правил](RULES.md) |
| Разобрать сбой, исчезнувший при повторе | [Мониторы](MONITORS.md) и [история CI](CI_HISTORY.md) |
| Найти дорогие повторы и управлять исключениями | [Эксплуатация](OPERATIONS.md) и [карантин](QUARANTINE.md) |
| Сверить доступные возможности | [Повторный аудит](REVIEW.md) и [матрица возможностей](CAPABILITY_MATRIX.md) |

Статическая находка указывает на фрагмент кода для проверки. Плагин записывает
результаты запуска. Причину сбоя нужно подтвердить отдельно. Перед повторным использованием
базы данных или модели прочитайте [руководство по миграции](MIGRATION_0.3.0.md).

```{toctree}
:maxdepth: 1
:caption: Работа с приложением

GUIDE
MIGRATION_0.3.0
RULES
MONITORS
CI_HISTORY
OPERATIONS
QUARANTINE
SARIF_ACTION
api_reference
```

```{toctree}
:maxdepth: 1
:caption: Устройство и проверка результатов

REVIEW
CAPABILITY_MATRIX
LIMITATIONS
architecture
architecture_summary
RULE_METRICS
BENCHMARK
EVALUATION
```

```{toctree}
:maxdepth: 1
:caption: Поддержка проекта

readthedocs
DELIVERY
security_audit
```

```{toctree}
:maxdepth: 1
:caption: Предыдущие версии и архивные отчёты

AUDIT
MIGRATION_0.2.3
MIGRATION_0.2.2
MIGRATION_0.2.1
IMPLEMENTATION_STATUS.RU
REMEDIATION.RU
research_paper.RU
history/0.2.0/README
```
