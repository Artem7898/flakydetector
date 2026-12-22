// Display text is separate from the stable API codes used for filtering and exports.
const labels = {
  pass_on_retry: ['Pass on retry', 'Успех после повтора'],
  intermittent_same_commit: ['Different outcomes on one commit', 'Разные исходы на одном коммите'],
  failure_rate_window: ['Recent failure rate', 'Доля сбоев за последние запуски'],
  order_permutation: ['Execution order', 'Порядок выполнения'],
  worker_specific: ['Execution environment', 'Окружение запуска'],
  timeout_variance: ['Timing variation', 'Разброс времени выполнения'],
  infra_blast_radius: ['Failures in the same run', 'Сбои в одном прогоне'],
  static_risk_only: ['Static risk only', 'Только статический риск'],

  detected: ['Detected', 'Обнаружено'],
  not_detected: ['Not detected', 'Не обнаружено'],
  insufficient_evidence: ['Insufficient evidence', 'Недостаточно данных'],
  not_observed: ['Not observed', 'Не наблюдалось'],
  observed_flaky_behavior: ['Observed instability', 'Наблюдалась нестабильность'],
  elevated_failure_rate: ['Elevated failure rate', 'Повышенная доля сбоев'],
  order_dependent: ['Order dependence', 'Зависимость от порядка выполнения'],
  environment_specific_association: ['Associated with environment', 'Связь с окружением'],
  timing_pressure: ['Timing pressure', 'Нехватка времени'],
  infrastructure_incident: ['Infrastructure incident', 'Инцидент в инфраструктуре'],
  suspected_infrastructure_incident: ['Possible infrastructure incident', 'Возможный инцидент в инфраструктуре'],
  risk_detected: ['Static risk detected', 'Обнаружен статический риск'],

  high: ['High confidence', 'Высокая уверенность'],
  medium: ['Medium confidence', 'Средняя уверенность'],
  low: ['Low confidence', 'Низкая уверенность'],
  none: ['Confidence unavailable', 'Уверенность не оценена'],

  passed: ['Passed', 'Успех'],
  failed: ['Failed', 'Сбой'],
  error: ['Error', 'Ошибка'],
  skipped: ['Skipped', 'Пропуск'],
  xfailed: ['Expected failure', 'Ожидаемый сбой'],
  xpassed: ['Unexpected pass', 'Неожиданный успех'],
  unknown: ['Unknown', 'Неизвестно'],
  incomplete: ['Incomplete', 'Не завершено'],
  rerun: ['Rerun', 'Повтор'],
  compatible: ['Compatible', 'Сопоставим'],
  incompatible: ['Incompatible', 'Несопоставим'],
};

export function runtimeLabel(language, code) {
  if (!Object.hasOwn(labels, code)) return code;
  return labels[code][language === 'ru' ? 1 : 0];
}
