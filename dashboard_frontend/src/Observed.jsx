import {useEffect, useRef, useState} from 'react';
import {runtimeGet, runtimePost, dailyRollup} from './api.js';
import {eventFileError, parseEventBatch} from './uploads.js';
import {validateRollup, validateMonitors, validateMetrics, validateQuarantine, displayMetric, matchedStaticFindings} from './product-contract.js';

export default function Observed({workspace, token, staticAnalysis = null}) {
  const [receipt, setReceipt] = useState(null);
  const [rollup, setRollup] = useState(null);
  const [repo, setRepo] = useState('');
  const [data, setData] = useState(null); const [stats, setStats] = useState(null);
  const [error, setError] = useState(null); const [pending, setPending] = useState(false);
  const [selected, setSelected] = useState(null); const [quarantine, setQuarantine] = useState([]);
  const [owner, setOwner] = useState(''); const [issue, setIssue] = useState(''); const [reason, setReason] = useState('');
  const controller = useRef(null); const generation = useRef(0);
  function clearHistory() {
    setData(null); setStats(null); setSelected(null); setQuarantine([]); setRollup(null);
  }
  function reset() {
    generation.current++;
    controller.current?.abort();
    clearHistory();
    setError(null); setPending(false); setOwner(''); setIssue(''); setReason('');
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
    setPending(true); setError(null);
    return {abort, id};
  }
  const current = op => generation.current === op.id && !op.abort.signal.aborted;
  async function load(target = repo, cursor) {
    if (!target.trim()) return;
    const op = begin();
    clearHistory();
    const args = [target, workspace, token, op.abort.signal];
    try {
      if (!cursor) {
        try {
          const [response, entries, metrics] = await Promise.all([
            runtimeGet('/monitors', ...args),
            runtimeGet('/quarantine', ...args),
            runtimeGet(`/stats/${encodeURIComponent(target)}`, ...args),
          ]);
          if (!current(op)) return;
          const checked = validateMonitors(response.data);
          const qs = validateQuarantine(entries.data);
          const ms = validateMetrics(metrics.data);
          setData(checked); setQuarantine(qs); setStats(ms);
          return;
        } catch (failure) {
          if (failure?.response?.status !== 413 || !current(op)) throw failure;
        }
      }
      const response = await dailyRollup(...args, cursor);
      if (current(op)) setRollup(validateRollup(response.data));
    } catch {
      if (current(op)) setError('Execution history is unavailable or invalid. Verify repo, workspace and events:read permission. No zero flake rate is inferred.');
    } finally {
      if (current(op)) setPending(false);
    }
  }
  async function upload(files) {
    if (pending || !files?.length) return;
    setReceipt(null);
    if (files.length !== 1) { setError('Select a single .jsonl file.'); return; }
    const file = files[0];
    const validationError = eventFileError(file);
    if (validationError) { setError(validationError); return; }
    const op = begin();
    try {
      const batch = parseEventBatch(await file.text(), repo);
      if (!current(op)) return;
      const response = await runtimePost('/events', {events: batch.events}, workspace, token, op.abort.signal);
      if (!current(op)) return;
      const {added, duplicates} = response.data;
      if (![added, duplicates].every(n => Number.isSafeInteger(n) && n >= 0)) throw new Error();
      selectRepo(batch.repo);
      setReceipt({added, duplicates, repos: batch.repos});
      if (batch.repo) await load(batch.repo);
    } catch {
      if (current(op)) setError('Event upload rejected. Verify workspace, schema, batch size (2,000 events) and events:write permission.');
    } finally {
      if (current(op)) setPending(false);
    }
  }
  const chosenAttempt = data?.attempts.find(a => selected?.evidence_ids.some(id => a.event_ids.includes(id)));
  const eligible = selected?.status === 'detected' && selected.nodeid !== '<session>' && chosenAttempt?.complete
    && selected.monitor !== 'static_risk_only';
  async function quarantineSelected() {
    if (!eligible || !owner.trim() || !issue.trim() || reason.trim().length < 10) { setError('Select observed test evidence and provide owner, issue and a reason (10+ characters).'); return; }
    if (!window.confirm('Create a 7-day quarantine? Tests must continue running; evidence and outcomes are not changed.')) return;
    const op = begin();
    try {
      await runtimePost('/quarantine', {repo, nodeid: chosenAttempt.nodeid, source_hash: chosenAttempt.provenance.source_hash, owner, issue, reason, ttl_days: 7}, workspace, token, op.abort.signal);
      if (current(op)) await load();
    } catch { if (current(op)) setError('Quarantine requires quarantine:write and a valid exact selector.'); }
    finally { if (current(op)) setPending(false); }
  }
  async function updateQuarantine(q, action) {
    const note = window.prompt(`${action === 'renew' ? 'Renew for 7 days' : 'Revoke'} quarantine. Enter a review reason (10+ characters):`);
    if (!note || note.trim().length < 10) return;
    const op = begin();
    try {
      await runtimePost(`/quarantine/${encodeURIComponent(q.id)}/${action}`, {expected_version: q.version, reason: note, ttl_days: 7}, workspace, token, op.abort.signal);
      if (current(op)) await load();
    } catch { if (current(op)) setError('Update rejected. Refresh version, permission and expiry. No evidence was changed.'); }
    finally { if (current(op)) setPending(false); }
  }
  const timeline = data?.attempts.filter(a => !selected || selected.evidence_ids.some(id => a.event_ids.includes(id))) ?? [];
  const matched = matchedStaticFindings(staticAnalysis, chosenAttempt);
  const metrics = stats?.metrics;
  return <section className="card observed-panel">
    <p className="eyebrow">RECORDED EXECUTIONS · SEPARATE FROM STATIC RISK</p><h2>Observed behavior</h2>
    <p className="muted">Monitors compare declared provenance. Matching a static rule never establishes root cause. Independent runs and retry attempts remain distinct.</p>
    <div className="search-row"><label>Repository identity<input aria-label="Runtime repository" value={repo} onChange={e => selectRepo(e.target.value)} placeholder="owner/repository"/></label><button className="secondary" disabled={!repo.trim() || pending} onClick={() => load()}>{pending ? 'Loading…' : 'Load history'}</button></div>
    <div className="upload-box" onDragOver={event => event.preventDefault()} onDrop={event => {
      event.preventDefault();
      upload(event.dataTransfer.files);
    }}>
    <label>Import execution history — recorder events (.jsonl only)<input aria-label="Execution events" aria-describedby="event-upload-help" type="file" disabled={pending} onChange={event => {
      upload(Array.from(event.currentTarget.files));
      event.currentTarget.value = '';
    }}/></label>
    <p id="event-upload-help" className="field-help">This is not the Python source checker. Use File / ZIP above to analyze test code. All files are visible here, but only recorder .jsonl files are accepted (5 MB; at most 2,000 events per batch; events:write permission).</p>
    </div>
    {receipt && <div className="notice">
      <p role="status">Added: {receipt.added} · Duplicates: {receipt.duplicates}</p>
      {receipt.repos.length === 1 ? <p>{receipt.repos[0]}</p> :
        <label>Imported repositories<select value={receipt.repos.includes(repo) ? repo : ''}
          onChange={e => { const target = e.target.value; selectRepo(target); load(target); }}>
          <option value="">Choose a repository</option>
          {receipt.repos.map(name => <option key={name}>{name}</option>)}
        </select></label>}
    </div>}
    {error && <p role="alert" className="notice warning">{error}</p>}
    {pending && <p role="status">Updating history…</p>}
    {rollup && <section>
      <h3>Daily call outcomes (UTC)</h3>
      <p className="notice">This history exceeds the replay limit. Counts include retries and exclude expected outcomes. First-attempt rates and monitors are unavailable.</p>
      <DailyTrend days={rollup.daily} calls/>
      {rollup.next_cursor && <button onClick={() => load(repo, rollup.next_cursor)}>Older days</button>}
    </section>}
    {!pending && !rollup && !data && <p className="notice">No execution history loaded. Runtime reliability is unavailable, not 100%.</p>}
    {data && <>
      <p>{data.attempts.length} recorded attempts · {data.observations.filter(o => o.status === 'detected').length} detected monitor observations</p>
      <div className="monitor-list">{data.observations.map(o => <button className={`monitor-row ${o.status}`} key={o.observation_id} onClick={() => setSelected(o)}><strong>{o.monitor}</strong><span>{o.status} · {o.verdict}</span><small>{o.nodeid}</small></button>)}</div>
      {selected && <article className="finding"><h3>{selected.verdict} · {selected.confidence} confidence</h3><p>{selected.nodeid}</p>
        <h4>What was observed</h4>{selected.facts.map((fact, i) => <p key={i}>{fact}</p>)}
        <h4>Not established</h4>{selected.limitations.map((fact, i) => <p key={i}>{fact}</p>)}
        <p>{selected.evidence_ids.length} event references · monitor version {selected.monitor_version}</p>
        <details><summary>Evidence identifiers</summary><pre>{selected.evidence_ids.join('\n')}</pre></details>
        <h4>Content-matched static evidence</h4>{matched.length ? matched.map(f => <p key={f.finding_id}>{f.rule_id} · {f.title}</p>) : <p>No matching source-file digest from the current static analysis.</p>}
        <p className="notice">Content matching is not authenticated repository identity. Neither a matched rule nor an uploaded event proves root cause or causal effect.</p>
      </article>}
      <details open={!!selected}><summary>Attempts and comparison boundaries</summary><div className="timeline">{timeline.map(a => <article key={`${a.run_id}:${a.invocation_id}:${a.attempt}`} className="attempt"><strong>{a.outcome} · attempt {a.attempt}</strong><span>{a.started_at} · {displayMetric(a.duration)} seconds</span><small>{a.nodeid} · worker {a.worker}</small>
        <p>Context: {a.comparison_status} · {a.complete ? 'terminal attempt' : 'incomplete attempt'}</p>{a.comparability_reasons.map((r, i) => <p key={i}>{r}</p>)}
        <details><summary>Run, invocation and recorded context</summary><pre>{JSON.stringify({run_id: a.run_id, invocation_id: a.invocation_id, revision: a.provenance.revision, dirty: a.provenance.dirty, components: a.provenance.components, event_ids: a.event_ids}, null, 2)}</pre></details></article>)}</div></details>
      {eligible && <details><summary>Governed quarantine</summary><p>Exact node ID and source hash · 7-day TTL · explicit approval. Tests continue to run.</p>
        <label>Owner<input value={owner} onChange={e => setOwner(e.target.value)}/></label><label>Issue<input value={issue} onChange={e => setIssue(e.target.value)}/></label><label>Reason<textarea value={reason} onChange={e => setReason(e.target.value)}/></label><button className="secondary" disabled={pending} onClick={quarantineSelected}>Create quarantine…</button></details>}
      <h3>Quarantine ownership</h3>{quarantine.length ? quarantine.map(q => <article className="notice" key={q.id}><strong>{q.nodeid}</strong><p>Owner {q.owner} · expires {q.expires_at} · {q.revoked_at ? 'REVOKED' : Date.parse(q.expires_at) <= Date.now() ? 'EXPIRED' : 'time-limited'} · version {q.version}</p><p>{q.issue} · {q.reason}</p>
        <button className="secondary" disabled={pending} onClick={() => updateQuarantine(q, 'renew')}>Review and renew…</button>{!q.revoked_at && <button className="secondary" disabled={pending} onClick={() => updateQuarantine(q, 'revoke')}>Revoke…</button>}</article>) : <p>No recorded quarantine entries.</p>}
      {metrics && <section className="runtime-metrics"><h3>Reliability measurements</h3><p>{metrics.population}</p>
        <dl>{[['First-attempt failure rate', metrics.first_attempt_failure_rate, true], ['Final failure rate after retries', metrics.final_failure_rate, true], ['Pass-on-retry invocations', metrics.pass_on_retry_count, false], ['Intermittent outcome rate', metrics.intermittent_outcome_rate, true], ['Independently reviewed static precision', metrics.static_finding_precision, true], ['Median time to triage (seconds)', metrics.median_time_to_triage_seconds, false], ['Median time to fix (seconds)', metrics.median_time_to_fix_seconds, false], ['Unresolved findings', metrics.unresolved_count, false], ['Expired quarantine', metrics.expired_quarantine_count, false]].map(([name, value, percent]) => <div key={name}><dt>{name}</dt><dd>{displayMetric(value, percent)}
          {percent && value !== null && <div className="bar-track" aria-hidden="true"><span style={{width: `${100 * value}%`}}/></div>}
        </dd></div>)}</dl>
        <p>{metrics.terminal_invocations} eligible terminal invocations · {metrics.ignored_or_incomplete} ignored/incomplete · {metrics.runs} recorded runs.</p>
        <details><summary>Daily trend (UTC)</summary><DailyTrend days={metrics.daily}/></details>
        {stats.change_points.map((signal, i) => <p key={i} className="notice warning">Exploratory change: {signal.nodeid}, {displayMetric(signal.before_rate, true)} → {displayMetric(signal.after_rate, true)}. {signal.limitation}</p>)}
        {metrics.limitations.map((l, i) => <p key={i} className="muted">{l}</p>)}
      </section>}
    </>}
  </section>;
}


function DailyTrend({days, calls = false}) {
  if (!days.length) return <p>No observations.</p>;
  return <div className="daily-trend" tabIndex={0} role="region" aria-label="Daily failure rates">
    <table>
      <caption>{calls ? 'Call failures including retries' : 'First-attempt failures'}</caption>
      <thead><tr><th scope="col">Date</th><th scope="col">{calls ? 'Calls' : 'Invocations'}</th>
        <th scope="col">Failures</th><th scope="col">Rate</th></tr></thead>
      <tbody>{days.map(day => {
        const rate = calls ? day.failed_call_rate : day.failure_rate;
        return <tr key={day.date}><th scope="row">{day.date}</th>
          <td>{calls ? day.calls : day.invocations}</td>
          <td>{calls ? day.failed_calls : day.failures}</td>
          <td>{displayMetric(rate, true)}
            {rate !== null && <div className="bar-track" aria-hidden="true"><span style={{width: `${100 * rate}%`}}/></div>}
          </td></tr>;
      })}</tbody>
    </table>
  </div>;
}
