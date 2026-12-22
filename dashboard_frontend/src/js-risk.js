/** Repository-local Node CLI. Parse test callbacks without importing test code. */
import {createHash} from 'node:crypto';
import {lstatSync, readFileSync, realpathSync} from 'node:fs';
import {isAbsolute, relative, resolve, sep} from 'node:path';
import {pathToFileURL} from 'node:url';
import {parseSync} from 'rolldown/utils';

const rules = new Map([
  ['fetch', ['FD-JS-NET-001', 'A fetch call may depend on an external service. Check the test transport.']],
  ['Math.random', ['FD-JS-RANDOM-001', 'An unseeded random value may change the outcome.']],
  ['Date.now', ['FD-JS-TIME-001', 'A clock read may depend on the wall clock.']],
  ['setTimeout', ['FD-JS-TIME-002', 'A fixed timer may depend on scheduler timing.']],
]);

function callee(node) {
  if (node.type === 'Identifier') return node.name;
  if (node.type === 'MemberExpression' && !node.computed && node.object.type === 'Identifier')
    return node.object.name + '.' + node.property.name;
  return '';
}

function resultsFor(file, source) {
  const parsed = parseSync(file, source);
  if (parsed.errors.length) throw new Error('Syntax errors');
  const results = [];
  const stack = [[parsed.program, false]];
  const starts = [0];
  for (const match of source.matchAll(/\r\n|[\n\r\u2028\u2029]/g)) starts.push(match.index + match[0].length);
  const uri = file.split('/').map(encodeURIComponent).join('/');
  while (stack.length) {
    const [node, inTest] = stack.pop();
    if (!node || typeof node !== 'object') continue;
    if (node.type === 'CallExpression') {
      const name = callee(node.callee);
      if (/^(test|it)(\.(only|concurrent))?$/.test(name)) {
        const callback = node.arguments.at(-1);
        if (['ArrowFunctionExpression', 'FunctionExpression'].includes(callback?.type))
          stack.push([callback.body, true]);
        continue;
      }
      if (inTest && rules.has(name)) {
        const [ruleId, text] = rules.get(name);
        let low = 0, high = starts.length;
        while (low + 1 < high) {
          const mid = (low + high) >>> 1;
          if (starts[mid] <= node.start) low = mid;
          else high = mid;
        }
        const region = {startLine: low + 1, startColumn: node.start - starts[low] + 1};
        const fingerprint = createHash('sha256').update(JSON.stringify([uri, ruleId, region])).digest('hex');
        results.push({ruleId, level: 'warning', message: {text},
          partialFingerprints: {'flakydetector-js/v1': fingerprint},
          locations: [{physicalLocation: {artifactLocation: {uri}, region}}]});
      }
    }
    for (const child of Object.values(node).reverse()) {
      if (child && typeof child === 'object') stack.push([child, inTest]);
    }
  }
  return results;
}

export function analyzeFiles(names, root = process.cwd()) {
  if (!names.length || names.length > 100) throw new Error('Expected 1 to 100 test files');
  const results = [];
  let failed = 0;
  const base = realpathSync(root);
  for (const name of new Set(names)) {
    try {
      const absolute = resolve(base, name);
      const path = relative(base, absolute);
      if (isAbsolute(path) || path.startsWith('..' + sep) || !/\.[cm]?[jt]sx?$/i.test(path)
        || realpathSync(absolute) !== absolute) throw new Error('Not a local JS/TS file');
      const info = lstatSync(absolute);
      if (!info.isFile() || info.size > 1_000_000) throw new Error('Invalid input size');
      const source = new TextDecoder('utf-8', {fatal: true}).decode(readFileSync(absolute));
      const findings = resultsFor(path.split(sep).join('/'), source);
      if (results.length + findings.length > 5000) throw new Error('Output limit reached');
      results.push(...findings);
    } catch {
      // The parser diagnostic may contain the complete source. Surface only a count.
      failed++;
    }
  }
  const driver = {name: 'FlakyDetector JS', semanticVersion: '1.0.0',
    rules: Array.from(rules.values(), ([id, text]) => ({id, shortDescription: {text}}))};
  const invocation = {executionSuccessful: failed === 0, properties: {failedFiles: failed}};
  return {version: '2.1.0', runs: [{tool: {driver}, columnKind: 'utf16CodeUnits', invocations: [invocation], results}]};
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const report = analyzeFiles(process.argv.slice(2));
    console.log(JSON.stringify(report));
    if (!report.runs[0].invocations[0].executionSuccessful) process.exitCode = 2;
  } catch {
    console.error('Supply 1 to 100 JavaScript or TypeScript test paths under the working directory.');
    process.exitCode = 2;
  }
}
