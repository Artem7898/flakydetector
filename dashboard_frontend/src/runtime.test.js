import test from 'node:test';
import assert from 'node:assert/strict';
import {parseEventBatch} from './uploads.js';
import {validateRollup} from './product-contract.js';

const rows = names => names.map(repo => JSON.stringify({repo})).join('\n');
test('auto-select the only repository, even with an empty or unrelated current selection', () => {
  for (const initial of ['', 'other/project', 'a/b']) {
    const result = parseEventBatch(rows(['a/b', 'a/b']) + '\n', initial);
    assert.equal(result.repo, 'a/b');
    assert.deepEqual(result.repos, ['a/b']);
    assert.equal(result.events.length, 2);
  }
});
test('multiple repositories require a matching selection', () => {
  const input = rows(['z/a', 'a/b', 'z/a']);
  assert.deepEqual(parseEventBatch(input).repos, ['a/b', 'z/a']);
  assert.equal(parseEventBatch(input, 'z/a').repo, 'z/a');
  assert.equal(parseEventBatch(input, 'other').repo, '');
});
test('reject empty, malformed, oversized and unidentifiable batches before posting', () => {
  for (const text of ['  ', '{broken', '{}', 'null', rows(['  ']), rows(Array(2001).fill('a/b'))]) {
    assert.throws(() => parseEventBatch(text));
  }
  assert.equal(parseEventBatch(rows(Array(2000).fill('a/b'))).events.length, 2000);
});
test('daily rollups distinguish missing measurements from zero observed failures', () => {
  const row = {date:'2026-01-01', events:3, runs:1, calls:0, failed_calls:0, failed_call_rate:null};
  const payload = {schema_version:'1', daily:[row], next_cursor:'2026-01-01'};
  assert.equal(validateRollup(payload), payload);
  for (const change of [{failed_call_rate:0}, {failed_calls:1}, {date:null}, {calls:1}, {calls:2,failed_call_rate:2}]) {
    assert.throws(() => validateRollup({...payload, daily:[{...row, ...change}]}));
  }
  const observed = {...row, calls:1, failed_call_rate:0};
  assert.equal(validateRollup({...payload, daily:[observed], next_cursor:null}).daily[0].failed_call_rate, 0);
});
