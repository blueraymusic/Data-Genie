let csrfToken = '';
export const setCsrfToken = (value) => {
  csrfToken = value || '';
};

const transientStatuses = new Set([502, 503, 504]);
const isTransientConnectionError = (error) =>
  error?.code === 'app_unavailable' || transientStatuses.has(error?.status);

const cancelledRequest = () => new DOMException('The request was cancelled.', 'AbortError');

function waitForReadRetry(signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(cancelledRequest());
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', abort);
      resolve();
    }, 250);
    function abort() {
      clearTimeout(timer);
      reject(cancelledRequest());
    }
    signal?.addEventListener('abort', abort, { once: true });
  });
}

export async function api(
  path,
  { method = 'GET', body, sessionId, signal, responseType = 'json' } = {},
) {
  const requestToken = csrfToken;
  const headers = {};
  if (csrfToken && method !== 'GET') headers['X-CSRF-Token'] = csrfToken;
  if (sessionId) headers['X-Session-ID'] = sessionId;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const options = {
    method,
    credentials: 'same-origin',
    headers,
    signal,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  };
  try {
    return await sendRequest(path, options, requestToken, responseType);
  } catch (error) {
    if (
      method !== 'GET' ||
      !isTransientConnectionError(error) ||
      error.retrySafe === false ||
      error.recovery === 'check_history' ||
      requestToken !== csrfToken
    )
      throw error;
    await waitForReadRetry(signal);
    if (requestToken !== csrfToken) throw error;
    return sendRequest(path, options, requestToken, responseType);
  }
}

async function sendRequest(path, options, requestToken, responseType) {
  const { signal, method } = options;
  if (signal?.aborted) throw cancelledRequest();
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    const failure = new Error(
      method === 'GET'
        ? 'Could not reach Data Genie. Check your connection and try again. For a local installation, start the server with npm start.'
        : 'Could not reach Data Genie. Check your connection and try again. For a local installation, start the server with npm start. Check History before retrying a change.',
    );
    failure.code = 'app_unavailable';
    failure.recovery = 'restart_server';
    throw failure;
  }
  if (signal?.aborted) throw cancelledRequest();
  let data;
  try {
    data = response.ok && responseType === 'blob' ? await response.blob() : await response.json();
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    let message =
      'The server returned an unreadable response. Check History before retrying a change.';
    if (method === 'GET')
      message = transientStatuses.has(response.status)
        ? 'Data Genie is temporarily unavailable. Try again in a moment.'
        : 'Data Genie returned an unreadable response. Try again.';
    const failure = new Error(message);
    if (!response.ok) failure.status = response.status;
    throw failure;
  }
  if (signal?.aborted) throw cancelledRequest();
  if (!response.ok) {
    if (
      response.status === 401 &&
      data?.auth_required &&
      requestToken === csrfToken &&
      !['/api/auth/login', '/api/auth/register'].includes(path)
    )
      window.dispatchEvent(new Event('genie-auth-expired'));
    const error = new Error(data?.error || 'The request could not be completed.');
    error.status = response.status;
    error.code = data?.code;
    error.recovery = data?.recovery;
    error.retrySafe = data?.retry_safe;
    throw error;
  }
  return data;
}

export function rememberSession(id) {
  try {
    if (id) sessionStorage.setItem('data-genie-session', JSON.stringify({ session_id: id }));
    else sessionStorage.removeItem('data-genie-session');
  } catch {
    /* In-memory sessions still work when storage is disabled. */
  }
}

export function savedSession() {
  try {
    return JSON.parse(sessionStorage.getItem('data-genie-session') || 'null')?.session_id;
  } catch {
    return null;
  }
}

export function databaseUploadProblem(file) {
  return !file?.size || file.size > 25 * 1024 * 1024
    ? 'Choose a SQLite file between 1 byte and 25 MB.'
    : '';
}

export async function encodeDatabase(file) {
  const problem = databaseUploadProblem(file);
  if (problem) throw new Error(problem);
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (let offset = 0; offset < bytes.length; offset += 8192)
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
  return btoa(binary);
}

export const quoteIdentifier = (name) => '"' + name.replaceAll('"', '""') + '"';
export const formatTime = (value) => (value ? new Date(value).toLocaleString() : '');
