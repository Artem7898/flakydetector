import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {analyzeFiles} from './js-risk.js';

test('JS and TS callbacks get distinct source-free findings without evaluating the module', t => {
  const root = mkdtempSync(join(tmpdir(), 'fd-js-'));
  t.after(() => rmSync(root, {recursive:true,force:true}));
  writeFileSync(join(root, 'suite ü.ts'), `throw Error('never run');\r\nconst n:number = 3;
test('hidden title', async () => {await fetch('hidden endpoint'); const ms:number = Date.now()});
it.only('second', () => {setTimeout(fn, 100); Math.random()});`);
  writeFileSync(join(root, 'clean.mjs'), "fetch('outside'); test.skip('x', () => fetch('no')); test('y', () => 'Date.now()')");
  const report = analyzeFiles(['suite ü.ts', 'clean.mjs', 'clean.mjs'], root);
  const {results,invocations} = report.runs[0];
  assert.equal(invocations[0].executionSuccessful,true);
  assert.deepEqual(results.map(r => r.ruleId), ['FD-JS-NET-001','FD-JS-TIME-001','FD-JS-TIME-002','FD-JS-RANDOM-001']);
  const location = results[0].locations[0].physicalLocation;
  assert.equal(location.artifactLocation.uri,'suite%20%C3%BC.ts');
  assert.deepEqual(location.region,{startLine:3,startColumn:41});
  assert.doesNotMatch(JSON.stringify(report), /hidden|never run/);
  assert.deepEqual(analyzeFiles(['suite ü.ts','clean.mjs'],root),report);
});

test('invalid and unavailable JS inputs leave an incomplete report without diagnostics', t => {
  const root = mkdtempSync(join(tmpdir(), 'fd-js-'));
  t.after(() => rmSync(root, {recursive:true,force:true}));
  writeFileSync(join(root, 'broken.cjs'), "const hidden = (");
  const report = analyzeFiles(['broken.cjs','missing.js','../outside.ts','other.py'],root);
  const [attempt] = report.runs[0].invocations;
  assert.equal(attempt.executionSuccessful,false);
  assert.equal(attempt.properties.failedFiles,4);
  assert.doesNotMatch(JSON.stringify(report),/hidden/);
  assert.throws(() => analyzeFiles([]));
});
