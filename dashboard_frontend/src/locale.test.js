import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {translate} from './locale.js';
import {ru} from './ru.js';

test('dashboard control text has a Russian translation and an English fallback', async () => {
  for (const name of ['App', 'Results', 'Observed']) {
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
