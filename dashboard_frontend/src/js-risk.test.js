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

function inlineFindings(t, source) {
  const root = mkdtempSync(join(tmpdir(), 'fd-js-'));
  t.after(() => rmSync(root, {recursive: true, force: true}));
  writeFileSync(join(root, 'spec.ts'), source);
  const [run] = analyzeFiles(['spec.ts'], root).runs;
  assert.equal(run.invocations[0].executionSuccessful, true);
  return run.results.map(result => [result.ruleId, result.locations[0].physicalLocation.region.startLine]);
}

test('the test signature selects the inline callback independently of timeout and options', t => {
  const rows = inlineFindings(t, [
    "test('plain', () => fetch('/'));",
    "test('timeout', () => fetch('/'), 5000);",
    "it.only('clock', async function () { Date.now() }, timeoutMs);",
    "test.concurrent('options', {timeout: 1000}, () => Math.random());",
    "it('timer', () => setTimeout(done, 100), {timeout: 5000});",
    "test(() => Date.now());",
    "it.skip('ignored', () => fetch('/'), 1000);",
    "test('no callback', {timeout: Date.now()});",
    "custom('plain', () => fetch('/'), 5000);",
  ].join('\n'));
  assert.deepEqual(rows, [
    ['FD-JS-NET-001', 1], ['FD-JS-NET-001', 2], ['FD-JS-TIME-001', 3],
    ['FD-JS-RANDOM-001', 4], ['FD-JS-TIME-002', 5], ['FD-JS-TIME-001', 6],
  ]);
});

test('declaring, returning or passing a function does not invoke it', t => {
  const rows = inlineFindings(t, `
    it('nested', () => {
      function unused() { fetch('/never') }
      const arrow = () => Math.random();
      const expression = function () { Date.now() };
      register(() => setTimeout(noop, 50));
      return () => fetch('/later');
    });
    test('other scope', () => { unused(); arrow(); expression() });
  `);
  assert.deepEqual(rows, []);
});

test('follow direct local calls and IIFEs once per source location, including recursive helpers', t => {
  const rows = inlineFindings(t, [
    "test('local helpers', () => {",
    "  run(); run();",
    "  function run() { fetch('/'); if (again) run(); }",
    "  const clock = function () { Date.now(); };",
    "  const draw = () => Math.random();",
    "  draw(); clock(); draw();",
    "  (() => setTimeout(fn, 50))();",
    "  (function () { function unused() { Date.now() } fetch('/now') })();",
    "});",
  ].join('\n'));
  assert.deepEqual(rows, [
    ['FD-JS-NET-001', 3], ['FD-JS-TIME-001', 4], ['FD-JS-RANDOM-001', 5],
    ['FD-JS-TIME-002', 7], ['FD-JS-NET-001', 8],
  ]);
});

test('local calls resolve in their defining block and stop at shadowing bindings', t => {
  const rows = inlineFindings(t, `
    test('lexical scope', () => {
      function hidden() { fetch('/not-called') }
      function helper() { Date.now() }
      function run() { helper() }
      { const helper = () => Math.random(); const hidden = noop; hidden(); run(); }
      ((hidden: () => void) => hidden())(noop);
      function* generator() { setTimeout(fn, 50) }
      generator();
    });
  `);
  assert.deepEqual(rows, [['FD-JS-TIME-001', 4]]);
});

test('nested calls can use a const initialized after the calling function was defined', t => {
  const rows = inlineFindings(t, [
    "test('chain', () => {",
    "  function run() { helper(); }",
    "  const helper = (() => fetch('/')) as () => unknown;",
    "  run();",
    "});",
    "it('iife arguments', () => ((x: number) => () => fetch('/unused'))(Date.now()));",
  ].join('\n'));
  assert.deepEqual(rows, [['FD-JS-NET-001', 3], ['FD-JS-TIME-001', 6]]);
});

test('local functions and destructured parameters mask unrelated helpers with the same name', t => {
  const rows = inlineFindings(t, `
    test('shadowing', () => {
      function hidden() { Math.random() }
      function fetch() { Date.now() }
      function call({ run: hidden = noop }) { hidden() }
      call({ run: noop });
      fetch();
    });
  `);
  assert.deepEqual(rows, [['FD-JS-TIME-001', 4]]);
});
