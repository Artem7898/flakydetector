import {useEffect, useRef, useState} from 'react';
import {runtimeGet, runtimePost, dailyRollup} from './api.js';
import RetryCosts from './RetryCosts.jsx';
import {useLocale} from './locale.js';
import {runtimeLabel} from './runtime-labels.js';
import {eventFileError, parseEventBatch} from './uploads.js';
import {
  validateRanking,
  validateRollup,
  validateMonitors,
  validateMetrics,
  validateQuarantine,
  matchedStaticFindings,
} from './product-contract.js';

export default function Observed({workspace, token, staticAnalysis = null}) {
  const {language, t, metric} = useLocale();
  const label = (code) => runtimeLabel(language, code);
  const [receipt, setReceipt] = useState(null);
  const [costs, setCosts] = useState(null);
  const [rollup, setRollup] = useState(null);
  const [repo, setRepo] = useState('');
  const [data, setData] = useState(null);
  const [stats, setStats] = useState(null);
  const [error, setError] = useState(null);
  const [pending, setPending] = useState(false);
  const [selected, setSelected] = useState(null);
  const [quarantine, setQuarantine] = useState(null);
  const [quarantineUnavailable, setQuarantineUnavailable] = useState(false);
  const controller = useRef(null);
  const generation = useRef(0);
  function clearHistory() {
    setData(null);
    setStats(null);
    setSelected(null);
    setQuarantine(null);
    setQuarantineUnavailable(false);
    setRollup(null);
    setCosts(null);
  }
  function reset() {
    generation.current++;
    controller.current?.abort();
    clearHistory();
    setError(null);
    setPending(false);
  }
  useEffect(() => {
    reset();
    setReceipt(null);
    return () => controller.current?.abort();
  }, [workspace, token]);
  function selectRepo(value) {
    reset();
    setRepo(value);
  }
  function begin() {
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    const id = ++generation.current;
    setPending(true);
    setError(null);
    return {abort, id};
  }
  const current = (op) => generation.current === op.id && !op.abort.signal.aborted;
  async function load(target = repo, cursor) {
    if (!target.trim()) return;
    const op = begin();
    clearHistory();
    const args = [target, workspace, token, op.abort.signal];
    // The replay limit applies to metrics and monitors, never to the separate quarantine list.
    // Optional projection has its own status. Older servers serve the original views.
    runtimeGet('/ranking', ...args)
      .then(response => { if (current(op)) setCosts(validateRanking(response.data)); })
      .catch(failure => {
        if (current(op) && failure.response?.status !== 404) setCosts(false);
      });
    await Promise.all([loadReplay(op, args, cursor), loadQuarantine(op, args)]);
    if (current(op)) setPending(false);
  }
  async function loadQuarantine(op, args) {
    try {
      const entries = await runtimeGet('/quarantine', ...args);
      if (current(op)) setQuarantine(validateQuarantine(entries.data));
    } catch {
      if (current(op)) setQuarantineUnavailable(true);
    }
  }
  async function loadReplay(op, args, cursor) {
    const [target] = args;
    try {
      if (!cursor) {
        try {
          const [response, metrics] = await Promise.all([
            runtimeGet('/monitors', ...args),
            runtimeGet(`/stats/${encodeURIComponent(target)}`, ...args),
          ]);
          if (!current(op)) return;
          const checked = validateMonitors(response.data);
          const ms = validateMetrics(metrics.data);
          setData(checked);
          setStats(ms);
          return;
        } catch (failure) {
          if (failure?.response?.status !== 413 || !current(op)) throw failure;
        }
      }
      const response = await dailyRollup(...args, cursor);
      if (current(op)) setRollup({...validateRollup(response.data), cursor});
    } catch {
      if (current(op))
        setError(
          'Execution history is unavailable or invalid. Verify repo, workspace and events:read permission. No zero flake rate is inferred.',
        );
    }
  }
  async function upload(files) {
    if (pending || !files?.length) return;
    setReceipt(null);
    if (files.length !== 1) {
      setError('Select a single .jsonl file.');
      return;
    }
    const file = files[0];
    const validationError = eventFileError(file);
    if (validationError) {
      setError(validationError);
      return;
    }
    const op = begin();
    try {
      const batch = parseEventBatch(await file.text(), repo);
      if (!current(op)) return;
      const response = await runtimePost('/events', {events: batch.events}, workspace, token, op.abort.signal);
      if (!current(op)) return;
      const {added, duplicates} = response.data;
      if (![added, duplicates].every((n) => Number.isSafeInteger(n) && n >= 0)) throw new Error();
      selectRepo(batch.repo);
      setReceipt({added, duplicates, repos: batch.repos});
      if (batch.repo) await load(batch.repo);
    } catch {
      if (current(op))
        setError(
          'Event upload rejected. Verify workspace, schema, batch size (2,000 events) and events:write permission.',
        );
    } finally {
      if (current(op)) setPending(false);
    }
  }
  const evidence = new Set(selected?.evidence_ids);
  const timeline = data?.attempts.filter((a) => !selected || a.event_ids.some((id) => evidence.has(id))) ?? [];
  const chosenAttempt = selected ? timeline[0] : null;
  const eligible =
    selected?.status === 'detected' &&
    selected.nodeid !== '<session>' &&
    chosenAttempt?.complete &&
    chosenAttempt.nodeid === selected.nodeid &&
    selected.monitor !== 'static_risk_only';
  async function quarantineSelected({owner, issue, reason}) {
    if (!eligible || !owner.trim() || !issue.trim() || reason.trim().length < 10) {
      setError('Select observed test evidence and provide owner, issue and a reason (10+ characters).');
      return;
    }
    if (
      !window.confirm(
        [
          t('Create a 7-day quarantine? Tests must continue running; evidence and outcomes are not changed.'),
          repo,
          chosenAttempt.nodeid,
          chosenAttempt.provenance.source_hash,
          chosenAttempt.provenance.revision,
          owner,
          issue,
          reason,
        ].join('\n'),
      )
    )
      return;
    const op = begin();
    try {
      await runtimePost(
        '/quarantine',
        {
          repo,
          nodeid: chosenAttempt.nodeid,
          source_hash: chosenAttempt.provenance.source_hash,
          owner,
          issue,
          reason,
          ttl_days: 7,
        },
        workspace,
        token,
        op.abort.signal,
      );
      if (current(op)) await load();
    } catch {
      if (current(op)) setError('Quarantine requires quarantine:write and a valid exact selector.');
    } finally {
      if (current(op)) setPending(false);
    }
  }
  async function updateQuarantine(q, action) {
    const note = window.prompt(
      `${t(action === 'renew' ? 'Renew for 7 days' : 'Revoke')} · ${t('Enter a review reason (10+ characters)')}`,
    );
    if (!note || note.trim().length < 10) return;
    const op = begin();
    try {
      await runtimePost(
        `/quarantine/${encodeURIComponent(q.id)}/${action}`,
        {expected_version: q.version, reason: note, ttl_days: 7},
        workspace,
        token,
        op.abort.signal,
      );
      if (current(op)) await load(repo, rollup?.cursor);
    } catch {
      if (current(op)) setError('Update rejected. Refresh version, permission and expiry. No evidence was changed.');
    } finally {
      if (current(op)) setPending(false);
    }
  }
  const matched = matchedStaticFindings(staticAnalysis, chosenAttempt);
  const metrics = stats?.metrics;
  return (
    <section className="card observed-panel">
      <p className="eyebrow">{t('RECORDED EXECUTIONS · SEPARATE FROM STATIC RISK')}</p>
      <h2>{t('Observed behavior')}</h2>
      <p className="muted">
        {t(
          'Monitors compare declared provenance. Matching a static rule never establishes root cause. Independent runs and retry attempts remain distinct.',
        )}
      </p>
      <div className="search-row">
        <label>
          {t('Repository identity')}
          <input value={repo} onChange={(e) => selectRepo(e.target.value)} placeholder="owner/repository" />
        </label>
        <button className="secondary" disabled={!repo.trim() || pending} onClick={() => load()}>
          {t(pending ? 'Loading…' : 'Load history')}
        </button>
      </div>
      <div
        className="upload-box"
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault();
          upload(event.dataTransfer.files);
        }}
      >
        <label>
          {t('Import execution history (.jsonl)')}
          <input
            aria-describedby="event-upload-help"
            type="file"
            disabled={pending}
            onChange={(event) => {
              upload(Array.from(event.currentTarget.files));
              event.currentTarget.value = '';
            }}
          />
        </label>
        <p id="event-upload-help" className="field-help">
          {t(
            'Choose or drop one .jsonl recorder file (5 MB and up to 2,000 events). Requires events:write. For Python code, use File / ZIP.',
          )}
        </p>
      </div>
      {receipt && (
        <div className="notice">
          <p role="status">
            {t('Added')}: {receipt.added} · {t('Duplicates')}: {receipt.duplicates}
          </p>
          {receipt.repos.length === 1 ? (
            <p>{receipt.repos[0]}</p>
          ) : (
            <label>
              {t('Imported repositories')}
              <select
                value={receipt.repos.includes(repo) ? repo : ''}
                onChange={(e) => {
                  const target = e.target.value;
                  selectRepo(target);
                  load(target);
                }}
              >
                <option value="">{t('Choose a repository')}</option>
                {receipt.repos.map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
            </label>
          )}
        </div>
      )}
      {error && (
        <p role="alert" className="notice warning">
          {t(error)}
        </p>
      )}
      {pending && <p role="status">{t('Updating history…')}</p>}
      {costs === false ? <p role="status">{t('Retry costs unavailable.')}</p> : <RetryCosts report={costs} />}
      {rollup && (
        <section>
          <h3>{t('Daily call outcomes (UTC)')}</h3>
          <p className="notice">
            {t(
              'This history exceeds the replay limit. Counts include retries and exclude expected outcomes. Full monitor replay is unavailable.',
            )}
          </p>
          <DailyTrend days={rollup.daily} calls />
          {rollup.next_cursor && <button onClick={() => load(repo, rollup.next_cursor)}>{t('Older days')}</button>}
        </section>
      )}
      {!pending && !rollup && !data && (
        <p className="notice">{t('No execution history loaded. Runtime reliability is unavailable, not 100%.')}</p>
      )}
      {quarantineUnavailable && (
        <p className="notice warning" role="alert">
          {t('Quarantine records could not be loaded. Retry loading history.')}
        </p>
      )}
      {quarantine !== null && (
        <section aria-label={t('Quarantine ownership')}>
          <h3>{t('Quarantine ownership')}</h3>
          {quarantine.length ? (
            quarantine.map((q) => (
              <article className="notice" key={q.id}>
                <strong>{q.nodeid}</strong>
                <p>
                  {t('Owner')} {q.owner} · {t('expires')} {q.expires_at} ·{' '}
                  {t(q.revoked_at ? 'REVOKED' : Date.parse(q.expires_at) <= Date.now() ? 'EXPIRED' : 'time-limited')} ·{' '}
                  {t('version')} {q.version}
                </p>
                <p>
                  {q.issue} · {q.reason}
                </p>
                <button className="secondary" disabled={pending} onClick={() => updateQuarantine(q, 'renew')}>
                  {t('Review and renew…')}
                </button>
                {!q.revoked_at && (
                  <button className="secondary" disabled={pending} onClick={() => updateQuarantine(q, 'revoke')}>
                    {t('Revoke…')}
                  </button>
                )}
              </article>
            ))
          ) : (
            <p>{t('No recorded quarantine entries.')}</p>
          )}
        </section>
      )}
      {data && (
        <>
          <p>
            {data.attempts.length} {t('recorded attempts')} ·{' '}
            {data.observations.filter((o) => o.status === 'detected').length} {t('detected monitor observations')}
          </p>
          <div className="monitor-list">
            {data.observations.map((o) => (
              <button
                className={`monitor-row ${o.status}`}
                key={o.observation_id}
                aria-pressed={selected === o}
                onClick={() => setSelected(o)}
              >
                <strong>{label(o.monitor)}</strong>
                <span>
                  {label(o.status)}
                  {o.status !== o.verdict && <> · {label(o.verdict)}</>}
                </span>
                <small>{o.nodeid}</small>
              </button>
            ))}
          </div>
          {selected && (
            <article className="finding">
              <h3>
                {label(selected.verdict)} · {label(selected.confidence)}
              </h3>
              <p>{selected.nodeid}</p>
              <details>
                <summary>{t('Original API codes')}</summary>
                {['monitor', 'status', 'verdict', 'confidence'].map((key) => (
                  <div key={key}>
                    {key} <code>{selected[key]}</code>
                  </div>
                ))}
              </details>
              <h4>{t('What was observed')}</h4>
              {selected.facts.map((fact, i) => (
                <p key={i}>{fact}</p>
              ))}
              <h4>{t('Not established')}</h4>
              {selected.limitations.map((fact, i) => (
                <p key={i}>{fact}</p>
              ))}
              <p>
                {selected.evidence_ids.length} {t('event references')} · {t('monitor version')}{' '}
                {selected.monitor_version}
              </p>
              <details>
                <summary>{t('Evidence identifiers')}</summary>
                <pre>{selected.evidence_ids.join('\n')}</pre>
              </details>
              <h4>{t('Content-matched static evidence')}</h4>
              {matched.length ? (
                matched.map((f) => (
                  <p key={f.finding_id}>
                    {f.rule_id} · {f.title}
                  </p>
                ))
              ) : (
                <p>{t('No matching source-file digest from the current static analysis.')}</p>
              )}
              <p className="notice">
                {t(
                  'Content matching is not authenticated repository identity. Neither a matched rule nor an uploaded event proves root cause or causal effect.',
                )}
              </p>
            </article>
          )}
          <details open={!!selected}>
            <summary>{t('Attempts and comparison boundaries')}</summary>
            <div className="timeline">
              {timeline.map((a) => (
                <article key={`${a.run_id}:${a.invocation_id}:${a.attempt}`} className="attempt">
                  <strong>
                    {label(a.outcome)} · {t('attempt')} {a.attempt}
                  </strong>
                  <span>
                    {a.started_at} · {metric(a.duration)} {t('seconds')}
                  </span>
                  <small>
                    {a.nodeid} · {t('worker')} {a.worker}
                  </small>
                  <p>
                    {t('Context:')} {label(a.comparison_status)} ·{' '}
                    {t(a.complete ? 'terminal attempt' : 'incomplete attempt')}
                  </p>
                  {a.comparability_reasons.map((r, i) => (
                    <p key={i}>{r}</p>
                  ))}
                  <details>
                    <summary>{t('Run, invocation and recorded context')}</summary>
                    <pre>
                      {JSON.stringify(
                        {
                          run_id: a.run_id,
                          invocation_id: a.invocation_id,
                          outcome: a.outcome,
                          comparison_status: a.comparison_status,
                          revision: a.provenance.revision,
                          dirty: a.provenance.dirty,
                          components: a.provenance.components,
                          event_ids: a.event_ids,
                        },
                        null,
                        2,
                      )}
                    </pre>
                  </details>
                </article>
              ))}
            </div>
          </details>
          {eligible && (
            <details>
              <summary>{t('Governed quarantine')}</summary>
              <p>{t('Exact node ID and source hash · 7-day TTL · explicit approval. Tests continue to run.')}</p>
              <p className="hash">
                {repo} · {chosenAttempt.nodeid} · {chosenAttempt.provenance.source_hash}
              </p>
              <QuarantineFields
                key={JSON.stringify([
                  workspace,
                  repo,
                  chosenAttempt.nodeid,
                  chosenAttempt.provenance.source_hash,
                  chosenAttempt.provenance.revision,
                ])}
                pending={pending}
                onCreate={quarantineSelected}
              />
            </details>
          )}
          {metrics && (
            <section className="runtime-metrics">
              <h3>{t('Reliability measurements')}</h3>
              <p>{t(metrics.population)}</p>
              <dl>
                {[
                  ['First-attempt failure rate', metrics.first_attempt_failure_rate, true],
                  ['Final failure rate after retries', metrics.final_failure_rate, true],
                  ['Pass-on-retry invocations', metrics.pass_on_retry_count, false],
                  ['Intermittent outcome rate', metrics.intermittent_outcome_rate, true],
                  ['Independently reviewed static precision', metrics.static_finding_precision, true],
                  ['Median time to triage (seconds)', metrics.median_time_to_triage_seconds, false],
                  ['Median time to fix (seconds)', metrics.median_time_to_fix_seconds, false],
                  ['Unresolved findings', metrics.unresolved_count, false],
                  ['Expired quarantine', metrics.expired_quarantine_count, false],
                ].map(([name, value, percent]) => (
                  <div key={name}>
                    <dt>{t(name)}</dt>
                    <dd>
                      {metric(value, percent)}
                      {percent && value !== null && (
                        <div className="bar-track" aria-hidden="true">
                          <span style={{width: `${100 * value}%`}} />
                        </div>
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
              <p>
                {metrics.terminal_invocations} {t('eligible terminal invocations')} · {metrics.ignored_or_incomplete}{' '}
                {t('ignored/incomplete')} · {metrics.runs} {t('recorded runs')}.
              </p>
              <details>
                <summary>{t('Daily trend (UTC)')}</summary>
                <DailyTrend days={metrics.daily} />
              </details>
              {stats.change_points.map((signal, i) => (
                <p key={i} className="notice warning">
                  {t('Exploratory change:')} {signal.nodeid}, {metric(signal.before_rate, true)} →{' '}
                  {metric(signal.after_rate, true)}. {signal.limitation}
                </p>
              ))}
              {metrics.limitations.map((l, i) => (
                <p key={i} className="muted">
                  {t(l)}
                </p>
              ))}
            </section>
          )}
        </>
      )}
    </section>
  );
}

function DailyTrend({days, calls = false}) {
  const {t, metric} = useLocale();
  if (!days.length) return <p>{t('No observations.')}</p>;
  return (
    <div className="daily-trend" tabIndex={0} role="region" aria-label={t('Daily failure rates')}>
      <table>
        <caption>{t(calls ? 'Call failures including retries' : 'First-attempt failures')}</caption>
        <thead>
          <tr>
            <th scope="col">{t('Date')}</th>
            <th scope="col">{t(calls ? 'Calls' : 'Invocations')}</th>
            <th scope="col">{t('Failures')}</th>
            <th scope="col">{t('Rate')}</th>
          </tr>
        </thead>
        <tbody>
          {days.map((day) => {
            const rate = calls ? day.failed_call_rate : day.failure_rate;
            return (
              <tr key={day.date}>
                <th scope="row">{day.date}</th>
                <td>{calls ? day.calls : day.invocations}</td>
                <td>{calls ? day.failed_calls : day.failures}</td>
                <td>
                  {metric(rate, true)}
                  {rate !== null && (
                    <div className="bar-track" aria-hidden="true">
                      <span style={{width: `${100 * rate}%`}} />
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// A different target gets a fresh draft. Successful submissions reload the history,
// unmounting these fields even if the same observation is selected again.
function QuarantineFields({pending, onCreate}) {
  const {t} = useLocale();
  const [owner, setOwner] = useState('');
  const [issue, setIssue] = useState('');
  const [reason, setReason] = useState('');
  return (
    <>
      <label>
        {t('Owner')}
        <input value={owner} onChange={(e) => setOwner(e.target.value)} />
      </label>
      <label>
        {t('Issue')}
        <input value={issue} onChange={(e) => setIssue(e.target.value)} />
      </label>
      <label>
        {t('Reason')}
        <textarea value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      <button className="secondary" disabled={pending} onClick={() => onCreate({owner, issue, reason})}>
        {t('Create quarantine…')}
      </button>
    </>
  );
}
