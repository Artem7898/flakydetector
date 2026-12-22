import {useState} from 'react';
import {useLocale} from './locale.js';
import {diagnosticText, verdictLabel} from './contract.js';
import {exportAnalysis} from './api.js';
import {sourceExpired} from './product-contract.js';

function SourceEvidence({pattern, snapshots}) {
  const {t} = useLocale();
  const {location} = pattern;
  const source = snapshots.find((item) => item.file_path === location.file_path);
  return (
    <details className="source-evidence">
      <summary>
        {t('Open captured source ·')} {location.file_path}:{location.line_start}
      </summary>
      {source ? (
        <>
          <p className="muted hash">
            {t('Original source SHA-256')} {source.sha256} · {t('displayed content is redacted and may differ')}
          </p>
          <pre className="source-code" tabIndex={0}>
            {source.content.split('\n').map((line, index) => (
              <span
                className={
                  index + 1 >= location.line_start && index + 1 <= (location.line_end ?? location.line_start)
                    ? 'source-line highlighted'
                    : 'source-line'
                }
                key={index}
              >
                <span className="line-number" aria-hidden="true">
                  {index + 1}
                </span>
                {line || ' '}
                {'\n'}
              </span>
            ))}
          </pre>
        </>
      ) : (
        <p className="muted">
          {t('Source access is disabled, denied or expired. This is not evidence of a clean file.')}
        </p>
      )}
    </details>
  );
}

export default function Results({payload, snapshot, stale, token}) {
  const {t, number} = useLocale();
  const [exportError, setExportError] = useState(null);
  async function download(format, withSource = false) {
    if (
      withSource &&
      !window.confirm(
        t('This export contains redacted source code. Redaction is best-effort. Confirm that you may share it.'),
      )
    )
      return;
    try {
      const response = await exportAnalysis(payload, token, format, withSource);
      const url = URL.createObjectURL(new Blob([JSON.stringify(response.data, null, 2)], {type: 'application/json'}));
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `flakydetector-${payload.analysis_id}.${format === 'sarif' ? 'sarif' : 'json'}`;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setExportError(null);
    } catch {
      setExportError('Export denied, expired, or unavailable. No local fallback with source was created.');
    }
  }
  const modelRisk = payload.results.some((test) => test.backend_used === 'ml' && test.result_kind === 'test_candidate')
    ? payload.tests_with_model_risk
    : null;
  const [filter, setFilter] = useState('');
  const [onlyRisk, setOnlyRisk] = useState(false);
  const visible = payload.results.filter(
    (test) =>
      `${test.file_path}::${test.test_name}`.toLowerCase().includes(filter.toLowerCase()) &&
      (!onlyRisk || test.verdict === 'risk_detected'),
  );
  const severities = ['critical', 'high', 'medium', 'low'].map((name) => ({
    name,
    count: payload.findings.filter((f) => f.severity === name).length,
  }));
  const maximum = Math.max(1, ...severities.map((item) => item.count));
  return (
    <section className="results-section" aria-live="polite">
      <div className="section-heading">
        <div>
          <p className="eyebrow">
            {t('CAPTURED ANALYSIS ·')} {payload.schema_version}
          </p>
          <h2>{t('Evidence, not a guess')}</h2>
        </div>
        <span className={`status status-${payload.status}`}>{payload.status}</span>
      </div>
      {stale && (
        <div className="notice warning" role="status" data-testid="stale-analysis">
          <strong>{t('Outdated result.')}</strong>{' '}
          {t(
            'The input or settings have changed. Findings below belong to the captured snapshot. Run analysis again to evaluate the current input.',
          )}
        </div>
      )}
      <div className="metrics-grid">
        <article className="metric">
          <span>{t('Target files')}</span>
          <strong>{payload.files_selected}</strong>
          <small>
            {payload.files_parsed} {t('parsed')} · {payload.files_rejected} {t('rejected')}
          </small>
        </article>
        <article className="metric">
          <span>{t('Test candidates')}</span>
          <strong>{payload.test_candidates}</strong>
          <small>{t('Static discovery · pytest collection not run')}</small>
        </article>
        <article className="metric">
          <span>{t('Unique risk locations')}</span>
          <strong>{payload.unique_risk_locations}</strong>
          <small>{t('Source file + line + column + rule')}</small>
        </article>
        <article className="metric">
          <span>{t('Affected candidates')}</span>
          <strong>{payload.tests_with_risk}</strong>
          <small>
            {t('Static')}: {payload.tests_with_static_risk ?? t('Unavailable')} · {t('Model')}:{' '}
            {modelRisk ?? t('Unavailable')}
          </small>
        </article>
      </div>
      <article className="card summary-card">
        <p>
          {t('Input:')} <strong>{snapshot.fileName ?? 'source'}</strong> {t('· ML requested:')}{' '}
          {t(snapshot.useMl ? 'yes' : 'no')} · {payload.context_files_selected} {t('context files')} ·{' '}
          {payload.evidence_links} {t('evidence links')} · {payload.diagnostic_groups} {t('diagnostic groups')}
        </p>
        <p className="muted">
          {t(
            'Finding no known risks does not prove stability. Static risk, detector confidence and raw model scores are not calibrated failure probabilities. Execution history is not connected to this scan.',
          )}
        </p>
        <div className="severity-bars" role="group" aria-label={t('Unique static risk locations by severity')}>
          {severities.map((item) => (
            <div key={item.name} className={`severity-row severity-${item.name}`}>
              <span>{t(item.name)}</span>
              <div className="bar-track">
                <span style={{width: `${(item.count / maximum) * 100}%`}} />
              </div>
              <strong>{item.count}</strong>
            </div>
          ))}
        </div>
        {payload.degraded_reason && (
          <p className="notice warning" role="alert">
            {t('Degraded mode:')} {payload.degraded_reason}
          </p>
        )}
        {payload.diagnostics.length > 0 && (
          <div className="diagnostics">
            <h3>{t('Analysis coverage and limitations')}</h3>
            {payload.diagnostics.map((item, index) => (
              <p key={index}>{diagnosticText(item)}</p>
            ))}
          </div>
        )}
        <details>
          <summary>{t('Identity and export')}</summary>
          <p className="hash">
            {t('Analysis ID:')} {payload.analysis_id}
            <br />
            {t('Request fingerprint:')} {payload.request_fingerprint}
          </p>
          <p className="muted">
            {t('Source policy:')} {payload.source_access}.{' '}
            {t('Ordinary JSON and SARIF exports omit source. A separate privileged export requires confirmation.')}
          </p>
          <button
            className="secondary"
            disabled={!payload.granted_scopes.includes('export')}
            onClick={() => download('json')}
          >
            {t('Export source-free JSON')}
          </button>
          <button
            className="secondary"
            disabled={!payload.granted_scopes.includes('export')}
            onClick={() => download('sarif')}
          >
            {t('Export SARIF 2.1.0')}
          </button>
          <button
            className="secondary"
            disabled={
              !payload.granted_scopes.includes('source:read') ||
              sourceExpired(payload) ||
              payload.source_access !== 'redacted'
            }
            onClick={() => download('json', true)}
          >
            {t('Export with source…')}
          </button>
          {exportError && <p role="alert">{t(exportError)}</p>}
        </details>
      </article>
      <section aria-label={t('Canonical findings')}>
        {payload.findings.map((finding) => (
          <article key={finding.finding_id} className={`card finding severity-${finding.severity}`}>
            <div className="finding-heading">
              <h3>
                {finding.rule_id} · {finding.title}
              </h3>
              <span>
                {t(finding.severity)} {t('static risk')}
              </span>
            </div>
            <p className="file-name">
              {finding.location.file_path}:{finding.location.line_start} · {finding.baseline_state}
            </p>
            <h4>{t('Observed in source')}</h4>
            {finding.facts.map((fact, index) => (
              <p key={index}>{fact}</p>
            ))}
            <h4>{t('Runtime evidence')}</h4>
            <p>
              {t('No runtime history is attached to this static finding. Open the observed-behavior panel separately.')}
            </p>
            <h4>{t('Verdict')}</h4>
            <p>{t('risk_detected · not an observed flaky test')}</p>
            <h4>{t('What this does not prove')}</h4>
            {finding.limitations.map((limit, index) => (
              <p key={index}>{limit}</p>
            ))}
            <details>
              <summary>{t('Suggested controlled experiments')}</summary>
              {finding.suggested_experiments.map((step, index) => (
                <p key={index}>
                  {index + 1}. {step}
                </p>
              ))}
            </details>
            <small className="hash">
              {t('Finding ID:')} {finding.finding_id}
            </small>
          </article>
        ))}
      </section>
      <div className="filter-bar">
        <label>
          {t('Find a test or file')}
          <input
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            placeholder={t('test_api.py or TestCheckout')}
          />
        </label>
        <label className="check">
          <input type="checkbox" checked={onlyRisk} onChange={(event) => setOnlyRisk(event.target.checked)} />{' '}
          {t('Risk verdicts only')}
        </label>
      </div>
      {visible.length === 0 && <p className="notice">{t('No results match the current filter.')}</p>}
      {visible.map((test, index) => (
        <article key={`${test.file_path}:${test.test_name}:${index}`} className="card test-card">
          <div className="test-heading">
            <span className="muted">
              {t(
                test.result_kind === 'test_candidate'
                  ? 'STATIC TEST CANDIDATE'
                  : 'DIAGNOSTIC GROUP · NOT A COLLECTED TEST',
              )}
            </span>
            <span className={`verdict verdict-${test.verdict}`}>{t(verdictLabel(test.verdict))}</span>
          </div>
          <h3>{test.test_name}</h3>
          <p className="file-name">{test.file_path}</p>
          <p className="score">
            {t('Static risk index:')}{' '}
            <strong>{test.risk_score === null ? t('Unavailable') : number(test.risk_score, 3)}</strong>{' '}
            {t('· backend:')} {test.backend_used}
            {test.model_score !== null && (
              <>
                {' '}
                {t('· uncalibrated model score:')} {number(test.model_score, 3)}
              </>
            )}
          </p>
          {test.patterns.length === 0 && test.log_anomalies.length === 0 && (
            <p className="muted">
              {t('No attributable known risk evidence in this group. This is not a runtime stability measurement.')}
            </p>
          )}
          {test.patterns.map((pattern, item) => (
            <section className={`finding severity-${pattern.severity}`} key={item}>
              <div className="finding-heading">
                <strong>{pattern.pattern_type.replaceAll('_', ' ')}</strong>
                <span>
                  {t(pattern.severity)} · {t('rule confidence')} {number(pattern.confidence, 2)}
                </span>
              </div>
              <p>{pattern.description}</p>
              <p className="file-name">
                {pattern.location.file_path}:{pattern.location.line_start}
              </p>
              {pattern.code_snippet.trim() ? (
                <pre className="snippet" tabIndex={0}>
                  {pattern.code_snippet}
                </pre>
              ) : (
                <p className="muted">{t('No source excerpt is available for this evidence.')}</p>
              )}
              {pattern.fix_suggestion && (
                <p className="next-step">
                  <strong>{t('What to inspect:')}</strong> {pattern.fix_suggestion}
                </p>
              )}
              <SourceEvidence pattern={pattern} snapshots={payload.source_snapshots} />
            </section>
          ))}
          {test.log_anomalies.map((anomaly, item) => (
            <section className="finding log-finding" key={item}>
              <strong>
                {t('Log evidence ·')} {t(anomaly.severity)}
              </strong>
              <p>{anomaly.description}</p>
              <pre className="snippet">{anomaly.log_entries.map((entry) => entry.raw_line).join('\n')}</pre>
            </section>
          ))}
          {test.fixtures.length > 0 && (
            <details className="fixture-details">
              <summary>
                {t('Resolved fixtures (')}
                {test.fixtures.length})
              </summary>
              {test.fixtures.map((fixture, item) => (
                <p key={item}>
                  <strong>{fixture.fixture_name}</strong> {t('· scope')} {fixture.scope} · {fixture.file_path}:
                  {fixture.line} · {t('dependencies')}: {fixture.dependencies.join(', ') || t('none')}
                </p>
              ))}
            </details>
          )}
          {test.diagnostics.map((item, key) => (
            <p className="notice warning" key={key}>
              {diagnosticText(item)}
            </p>
          ))}
        </article>
      ))}
    </section>
  );
}
