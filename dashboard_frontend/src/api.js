import {sourceUploadEndpoint} from './uploads.js';
// Defer the HTTP client until an operation actually needs it.
let client;
async function request(path, config) {
  client ??= import('axios').then(({default: axios}) => axios.create({baseURL: '/api/v1', timeout: 35000}));
  return (await client)(path, config);
}
const api = {
  get: request,
  post: (path, data, config) => request(path, {...config, method: 'post', data}),
};
const auth = (token) => (token ? {Authorization: `Bearer ${token}`} : {});
export const analyzeCode = (payload, token, signal, options = {}) =>
  api.post('/analyze', payload, {params: options, headers: auth(token), signal});
export const analyzeUpload = (file, useMl, token, signal, options = {}) => {
  const endpoint = sourceUploadEndpoint(file);
  const form = new FormData();
  form.append('file', file);
  return api.post(endpoint, form, {params: {use_ml: useMl, ...options}, headers: auth(token), signal});
};
export const searchSimilarTests = (query, token, signal) =>
  api.get('/search_similar', {params: {query}, headers: auth(token), signal});
export const exportAnalysis = (analysis, token, format, includeSource = false) =>
  api.post(
    '/export',
    {analysis, format, include_source: includeSource, confirm_source: includeSource},
    {params: {workspace: analysis.workspace}, headers: auth(token)},
  );
export const runtimeGet = (path, repo, workspace, token, signal) =>
  api.get(path, {params: {repo, workspace}, headers: auth(token), signal});
export const runtimePost = (path, payload, workspace, token, signal) =>
  api.post(path, payload, {params: {workspace}, headers: auth(token), signal});
export const dailyRollup = (repo, workspace, token, signal, cursor) =>
  api.get('/rollup', {params: {repo, workspace, limit: 90, cursor}, headers: auth(token), signal});
