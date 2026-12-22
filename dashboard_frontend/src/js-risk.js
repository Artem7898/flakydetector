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

function expression(node) {
  while (['ParenthesizedExpression', 'TSAsExpression', 'TSSatisfiesExpression', 'TSNonNullExpression'].includes(node?.type))
    node = node.expression;
  return node;
}

function inline(node) {
  return node?.type === 'ArrowFunctionExpression' || node?.type === 'FunctionExpression';
}

function testCallback(args) {
  // test(fn), test(name, fn[, timeout/options]), test(name, options, fn).
  if (!args.length || args.length > 3) return;
  const candidate = expression(args[args.length === 1 ? 0 : 1]);
  if (inline(candidate)) return candidate;
  if (args.length === 3 && ['ObjectExpression', 'Identifier', 'MemberExpression'].includes(candidate.type)) {
    const last = expression(args[2]);
    if (inline(last)) return last;
  }
}

// A null binding shadows an outer name but has no known callable body.
function bind(bindings, pattern, helper = null) {
  if (!pattern) return;
  switch (pattern.type) {
    case 'Identifier':
      bindings.set(pattern.name, helper);
      break;
    case 'AssignmentPattern':
      bind(bindings, pattern.left);
      break;
    case 'RestElement':
      bind(bindings, pattern.argument);
      break;
    case 'ArrayPattern':
      for (const item of pattern.elements) bind(bindings, item);
      break;
    case 'ObjectPattern':
      for (const item of pattern.properties) bind(bindings, item.value ?? item.argument);
      break;
  }
}

function blockScope(block, parent) {
  // Index declarations before calls (function hoisting). Other bindings mask outer helpers.
  const bindings = new Map();
  for (const statement of block.body) {
    if (statement.type === 'FunctionDeclaration') bind(bindings, statement.id, statement);
    if (statement.type === 'VariableDeclaration') {
      for (const {id, init} of statement.declarations) {
        const value = expression(init);
        bind(bindings, id, statement.kind === 'const' && inline(value) ? value : null);
      }
    }
  }
  return {bindings, parent};
}

function riskCalls(program) {
  const calls = [];
  const stack = [[program, null]];
  const visited = new Set();

  function enter(fn, parent) {
    // Findings identify source sites, even when a helper recurses or has several callers.
    if (!fn?.body || fn.generator || visited.has(fn)) return;
    visited.add(fn);
    const bindings = new Map();
    bind(bindings, fn.id);
    for (const param of fn.params) bind(bindings, param);
    stack.push([fn.body, {bindings, parent}]);
  }

  while (stack.length) {
    const [node, outer] = stack.pop();
    if (!node || typeof node !== 'object') continue;
    // Outside tests, keep discovering registrations inside suite wrappers. Inside tests,
    // only a direct invocation admits another function body.
    if (outer && (inline(node) || node.type === 'FunctionDeclaration')) continue;
    const scope = outer && node.type === 'BlockStatement' ? blockScope(node, outer) : outer;
    if (node.type === 'CallExpression') {
      const target = expression(node.callee);
      const name = callee(target);
      const base = name.split('.')[0];
      let owner = scope;
      while (owner && !owner.bindings.has(base)) owner = owner.parent;
      if (!owner && /^(test|it)(\.(only|concurrent))?$/.test(name)) {
        enter(testCallback(node.arguments), scope);
        continue;
      }
      if (scope) {
        if (!owner && rules.has(name)) calls.push({name, node});
        if (inline(target)) enter(target, scope);
        // Resolve in the defining scope. A hoisted caller can refer to a later const.
        if (owner && target.type === 'Identifier') enter(owner.bindings.get(name), owner);
      }
    }
    for (const child of Object.values(node)) {
      if (child && typeof child === 'object') stack.push([child, scope]);
    }
  }
  return calls.sort((a, b) => a.node.start - b.node.start);
}

function resultsFor(file, source) {
  const parsed = parseSync(file, source);
  if (parsed.errors.length) throw new Error('Syntax errors');
  const starts = [0];
  for (const match of source.matchAll(/\r\n|[\n\r\u2028\u2029]/g)) starts.push(match.index + match[0].length);
  const uri = file.split('/').map(encodeURIComponent).join('/');
  let line = 0;
  return riskCalls(parsed.program).map(({name, node}) => {
    const [ruleId, text] = rules.get(name);
    while (line + 1 < starts.length && starts[line + 1] <= node.start) line++;
    const region = {startLine: line + 1, startColumn: node.start - starts[line] + 1};
    const fingerprint = createHash('sha256').update(JSON.stringify([uri, ruleId, region])).digest('hex');
    return {ruleId, level: 'warning', message: {text},
      partialFingerprints: {'flakydetector-js/v1': fingerprint},
      locations: [{physicalLocation: {artifactLocation: {uri}, region}}]};
  });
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
  const driver = {name: 'FlakyDetector JS', semanticVersion: '1.1.0',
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
