import {useLocale} from './locale.js';

export default function RetryCosts({report}) {
  const {language, metric, t} = useLocale();
  if (!report) return null;
  const {coverage, rows, status} = report;
  if (status === 'disabled' && !coverage.expected && !coverage.scan_pending) return null;
  return (
    <section className="cost-report" aria-labelledby="retry-title">
      <h3 id="retry-title">{t('CI retry cost')}</h3>
      {coverage.expected > 0 && (
        <p className={coverage.is_complete ? 'muted' : 'notice warning'}>
          {t('Complete CI jobs')} {coverage.complete} / {coverage.expected}
          {' · '}{t('Workflow runs')} {coverage.runs}
          {' · '}{t('Missing')} {coverage.unavailable}
          {' · '}{t('Partial jobs')} {coverage.partial}
          {' · '}{t('Cancelled')} {coverage.cancelled}
        </p>
      )}
      {coverage.scan_pending && <p role="status">{t('CI import is incomplete.')}</p>}
      {status === 'disabled' && <p>{t('Start the aggregate worker to calculate retry costs.')}</p>}
      {status === 'catching_up' && (
        <p role="status">{t('Waiting for the aggregate worker. Pending invocations')} {report.pending}</p>
      )}
      {status === 'current' && (
        <>
          <p className="muted">
            {t('Recorded runner time across all retained invocations, excluding experiments. Parallel jobs may overlap.')}
            {' · '}{t('Updated')} <time dateTime={report.updated_at}>{new Date(report.updated_at).toLocaleString(language)}</time>
          </p>
          {!coverage.expected && <p>{t('CI job coverage is unknown.')}</p>}
          {rows.length === 0 ? <p>{t('No ordinary invocations recorded.')}</p> : (
            <div className="daily-trend" role="region" aria-labelledby="retry-title" tabIndex={0}>
              <table>
                <caption>{t('Tests by retry duration')} {report.more && t('(top 25)')}</caption>
                <thead><tr>
                  <th scope="col">{t('Test identity')}</th>
                  <th scope="col">{t('Retry seconds')}</th>
                  <th scope="col">{t('Affected runs')}</th>
                  <th scope="col">{t('First failures')}</th>
                  <th scope="col">{t('Final failures')}</th>
                  <th scope="col">{t('Comparable window')}</th>
                </tr></thead>
                <tbody>{rows.map(row => (
                  <tr key={row.nodeid}>
                    <th scope="row">{row.nodeid}</th>
                    <td>{metric(row.retry_seconds)}</td>
                    <td>{row.affected_runs} / {row.runs}</td>
                    <td>{metric(row.first_rate, true)} ({row.first_failures}/{row.first_observed})</td>
                    <td>{metric(row.final_rate, true)} ({row.final_failures}/{row.final_observed})</td>
                    <td>{row.window_size ? row.window_failures + '/' + row.window_size : t('Unavailable')}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
