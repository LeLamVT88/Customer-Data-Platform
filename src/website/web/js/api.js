export const API_BASE = `http://${location.hostname}:8000`;

export async function api(path, method = 'GET', body = null, headers = {}) {
  const options = { method, credentials: 'include', headers };
  if (body !== null) {
    options.headers = { 'Content-Type': 'application/json', ...headers };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(API_BASE + path, options);
  const data = await response.json();
  if (!response.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : 'Dữ liệu không hợp lệ.');
  }
  return data;
}
