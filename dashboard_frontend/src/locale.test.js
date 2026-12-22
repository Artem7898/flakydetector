import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {translate} from './locale.js';
import {runtimeLabel} from './runtime-labels.js';
import {ru} from './ru.js';

test('dashboard control text has a Russian translation and an English fallback', async () => {
  for (const name of ['App', 'Results', 'Observed', 'RetryCosts']) {
    const source = await readFile(new URL('./' + name + '.jsx', import.meta.url), 'utf8');
    for (const [, label] of source.matchAll(/\bt\(\s*'([^']+)'\s*,?\s*\)/g)) {
      assert.ok(Object.hasOwn(ru, label), label);
      assert.equal(translate('en', label), label);
      assert.notEqual(translate('ru', label), label);
    }
  }
  assert.equal(translate('ru', 'no_known_risk'), 'no_known_risk');
  assert.equal(translate('ru', 'toString'), 'toString');
});

test('runtime labels localize known codes and preserve future API values', () => {
  for (const code of [
    'pass_on_retry',
    'intermittent_same_commit',
    'failure_rate_window',
    'order_permutation',
    'worker_specific',
    'timeout_variance',
    'infra_blast_radius',
    'static_risk_only',
    'detected',
    'not_detected',
    'insufficient_evidence',
    'not_observed',
    'observed_flaky_behavior',
    'elevated_failure_rate',
    'order_dependent',
    'environment_specific_association',
    'timing_pressure',
    'infrastructure_incident',
    'suspected_infrastructure_incident',
    'risk_detected',
    'high',
    'medium',
    'low',
    'none',
    'passed',
    'failed',
    'error',
    'skipped',
    'xfailed',
    'xpassed',
    'unknown',
    'incomplete',
    'rerun',
    'compatible',
    'incompatible',
  ]) {
    assert.match(runtimeLabel('ru', code), /[А-Яа-яЁё]/, code);
    assert.notEqual(runtimeLabel('en', code), code);
  }
  assert.equal(runtimeLabel('ru', 'high'), 'Высокая уверенность');
  assert.equal(runtimeLabel('ru', 'future_monitor'), 'future_monitor');
});
