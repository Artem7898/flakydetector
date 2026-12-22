import {Component, lazy, Suspense, useEffect, useReducer, useRef} from 'react';
import {analyzeCode, analyzeUpload} from './api.js';
import {errorText, validateAnalysis} from './contract.js';
import {analysisIsStale, captureSnapshot, initialState, reducer} from './state.js';
import {Language, translate, useLocale, usePreferences} from './locale.js';
import Observed from './Observed.jsx';
import {sourceFreeReport} from './product-contract.js';
import {inspectSourceSelection, inspectSourceDrop} from './uploads.js';
import packageInfo from '../package.json';

const Results = lazy(() => import('./Results.jsx'));

class ResultBoundary extends Component {
  static contextType = Language;
  state = {failed: false};
  static getDerivedStateFromError() {
    return {failed: true};
  }
  render() {
    return this.state.failed ? (
      <section className="notice danger" role="alert">
        {translate(this.context, 'The report could not be displayed. Run a new analysis.')}
      </section>
    ) : (
      this.props.children
    );
  }
}

export default function App() {
  const preferences = usePreferences();
  return (
    <Language.Provider value={preferences.language}>
      <Dashboard {...preferences} />
    </Language.Provider>
  );
}

function Dashboard({language, theme, changeLanguage, changeTheme}) {
  const {t, number} = useLocale();
  const [state, dispatch] = useReducer(reducer, initialState);
  const sequence = useRef(0);
  const analysisController = useRef(null);
  const uploadInput = useRef(null);
  useEffect(
    () => () => {
      analysisController.current?.abort();
    },
    [],
  );
  useEffect(() => {
    const expires = state.result?.payload.source_expires_at;
    if (!expires) return;
    const timer = setTimeout(
      () => dispatch({type: 'expireSources', payload: sourceFreeReport(state.result.payload)}),
      Math.max(0, Date.parse(expires) - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [state.result]);
  const edit = (field, value) => dispatch({type: 'edit', field, value});

  async function analyze() {
    analysisController.current?.abort();
    const controller = new AbortController();
    analysisController.current = controller;
    const id = ++sequence.current;
    const snapshot = captureSnapshot(state);
    dispatch({type: 'analysisStart', id, snapshot});
    async function accept(data) {
      const payload = validateAnalysis(data);
      if (snapshot.mode === 'code') {
        const bytes = new TextEncoder().encode(snapshot.code);
        const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))]
          .map((x) => x.toString(16).padStart(2, '0'))
          .join('');
        if (payload.source_digests[snapshot.fileName] !== hash)
          throw new Error('Response digest does not match the submitted source.');
      }
      dispatch({type: 'analysisSuccess', id, payload});
    }
    try {
      const response =
        state.mode === 'file'
          ? await analyzeUpload(state.file, state.useMl, state.token, controller.signal, {
              workspace: snapshot.workspace,
              include_source: snapshot.includeSource,
            })
          : await analyzeCode(
              {file_content: snapshot.code, file_path: snapshot.fileName, use_ml_classifier: snapshot.useMl},
              state.token,
              controller.signal,
              {workspace: snapshot.workspace, include_source: snapshot.includeSource},
            );
      await accept(response.data);
    } catch (error) {
      if (controller.signal.aborted) return;
      // Syntax/coverage failures are structured results, not a silent blank screen.
      if (error?.response?.status === 422 && error.response.data?.detail?.schema_version) {
        try {
          await accept(error.response.data.detail);
          return;
        } catch (invalid) {
          dispatch({type: 'analysisFailure', id, error: errorText(invalid)});
          return;
        }
      }
      dispatch({type: 'analysisFailure', id, error: errorText(error)});
    }
  }
  function chooseSource(selection) {
    if (selection.kind === 'cancelled') return;
    // A changed/rejected upload must not publish the result of an older request.
    analysisController.current?.abort();
    dispatch({type: 'analysisCancel'});
    if (selection.kind === 'invalid') {
      if (uploadInput.current) uploadInput.current.value = '';
      dispatch({type: 'fileRejected', error: selection.error});
    } else {
      edit('file', selection.file);
    }
  }
  function dropSource(event) {
    event.preventDefault();
    if (uploadInput.current) uploadInput.current.value = '';
    chooseSource(inspectSourceDrop(event.dataTransfer));
  }
  function clearFile() {
    if (uploadInput.current) uploadInput.current.value = '';
    dispatch({type: 'clearFile'});
  }
  const validInput = state.mode === 'file' ? !!state.file : !!state.code.trim();
  return (
    <div className="dashboard">
      <header className="app-header">
        <a className="brand" href="/">
          Flaky<span>Detector</span>
          <small>{packageInfo.version}</small>
        </a>
        <div className="preferences">
          <label>
            {t('Language')}
            <select value={language} onChange={(e) => changeLanguage(e.target.value)}>
              <option lang="en" value="en">
                English
              </option>
              <option lang="ru" value="ru">
                Русский
              </option>
            </select>
          </label>
          <button aria-pressed={theme === 'dark'} onClick={() => changeTheme(theme === 'dark' ? 'light' : 'dark')}>
            <span aria-hidden="true">{theme === 'dark' ? '☾' : '☼'}</span> {t('Dark mode')}
          </button>
        </div>
      </header>
      <main className="workspace">
        <aside className="input-panel">
          <p className="eyebrow">{t('ANALYSIS WORKSPACE')}</p>
          <h1>
            {t('Inspect the risk.')}
            <br />
            {t('Keep the evidence.')}
          </h1>
          <p className="muted">
            {t('Inspect Python code without running it. A static risk score does not predict a failure rate.')}
          </p>
          <div className="mode-switch" role="group" aria-label={t('Input mode')}>
            <button
              className={state.mode === 'code' ? 'active' : ''}
              aria-pressed={state.mode === 'code'}
              onClick={() => edit('mode', 'code')}
            >
              {t('Paste code')}
            </button>
            <button
              className={state.mode === 'file' ? 'active' : ''}
              aria-pressed={state.mode === 'file'}
              onClick={() => edit('mode', 'file')}
            >
              {t('File / ZIP')}
            </button>
          </div>
          {state.mode === 'code' ? (
            <label className="editor-label">
              {t('Python test source')} · test_sample.py
              <textarea
                value={state.code}
                onChange={(event) => edit('code', event.target.value)}
                rows={9}
                spellCheck={false}
              />
            </label>
          ) : (
            <div
              className="upload-box"
              onDragOver={(event) => {
                event.preventDefault();
                event.dataTransfer.dropEffect = 'copy';
              }}
              onDrop={dropSource}
            >
              <label>
                {t('Source file or ZIP')}
                <input
                  ref={uploadInput}
                  aria-describedby="source-upload-help"
                  type="file"
                  onChange={(event) => chooseSource(inspectSourceSelection(event.currentTarget.files))}
                />
              </label>
              <p id="source-upload-help" className="field-help">
                {t(
                  'All files are visible in the picker. Select or drop one .py file (up to 1 MB) or .zip archive (up to 10 MB). For a folder or several tests, create a ZIP first. File types are checked after selection.',
                )}
              </p>
              <p role="status" data-testid="selected-source-file">
                {state.file
                  ? `${t('Selected')}: ${state.file.name} · ${number(state.file.size)} ${t('bytes')}`
                  : t('No source file selected.')}
              </p>
              <button className="secondary" onClick={clearFile}>
                {t('Clear file and return to code')}
              </button>
            </div>
          )}
          <div className="actions">
            <button className="primary" disabled={!validInput} onClick={analyze}>
              {t(state.pending ? 'Restart analysis' : 'Run analysis')}
            </button>
            {state.pending && (
              <button
                className="secondary"
                onClick={() => {
                  analysisController.current?.abort();
                  dispatch({type: 'analysisCancel'});
                }}
              >
                {t('Cancel')}
              </button>
            )}
          </div>
          {state.pending && <p role="status">{t('Analyzing the submitted snapshot… You can continue editing.')}</p>}
          {state.error && (
            <div className="notice danger" role="alert">
              <strong>{t('Analysis unavailable')}</strong>
              <pre>{t(state.error)}</pre>
            </div>
          )}
          {state.result && (
            <a className="jump" href="#report">
              {t('Go to results')}
            </a>
          )}
          <label className="check">
            <input type="checkbox" checked={state.useMl} onChange={(event) => edit('useMl', event.target.checked)} />{' '}
            {t('Request evaluated ML model')}
          </label>
          <p className="field-help">
            {t('Optional. Missing models are reported as degraded mode; rules remain available.')}
          </p>
          <label>
            {t('Workspace')}
            <input
              value={state.workspace}
              onChange={(event) => edit('workspace', event.target.value)}
              maxLength={100}
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={state.includeSource}
              onChange={(event) => edit('includeSource', event.target.checked)}
            />{' '}
            {t('Request a temporary redacted source view')}
          </label>
          <p className="field-help">
            {t(
              'Disabled by default on the server. Requires source:read and an explicit source policy. Reports remain source-free.',
            )}
          </p>
          <details className="credentials">
            <summary>{t('API access token')}</summary>
            <label>
              {t('API access token')}
              <input
                type="password"
                autoComplete="off"
                value={state.token}
                onChange={(event) => edit('token', event.target.value)}
              />
            </label>
            <p className="field-help">{t('Kept in memory only. Never included in exported analysis snapshots.')}</p>
          </details>
        </aside>
        <div className="output-panel" id="report" tabIndex={-1}>
          {state.result ? (
            <ResultBoundary key={state.result.payload.analysis_id}>
              <Suspense fallback={<p role="status">{t('Loading results…')}</p>}>
                <Results
                  payload={state.result.payload}
                  snapshot={state.result.snapshot}
                  stale={analysisIsStale(state)}
                  token={state.token}
                />
              </Suspense>
            </ResultBoundary>
          ) : (
            <section className="empty-state">
              <span className="eyebrow">{t('NO ANALYSIS YET')}</span>
              <h2>{t('Start with a Python test.')}</h2>
              <p>
                {t(
                  'Run the example, paste code or upload a file to see static risks and their locations. Execution history is shown separately.',
                )}
              </p>
            </section>
          )}
          <Observed workspace={state.workspace} token={state.token} staticAnalysis={state.result?.payload ?? null} />
          <section className="card related-section">
            <h2>{t('Related explanations')}</h2>
            <p className="muted">
              {t(
                'Online search is disabled. Use the offline RAG adapter for related explanations. They remain unverified hypotheses.',
              )}
            </p>
          </section>
        </div>
      </main>
      <footer>
        {t('FlakyDetector · Research-oriented test reliability tooling · Static risk is not observed nondeterminism.')}
      </footer>
    </div>
  );
}
