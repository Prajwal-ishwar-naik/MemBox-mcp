const API_BASE = import.meta.env.VITE_API_BASE || '/api';

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

export const api = {
  health: () => request('/health'),
  sendMessage: ({ sessionId, message, history = [], userId = 'default', useCache = true }) =>
    request('/chat', {
      method: 'POST',
      body: JSON.stringify({
        session_id: sessionId,
        message,
        history: history.map((m) => ({ role: m.role, content: m.content })),
        user_id: userId,
        use_cache: useCache,
      }),
    }),
  getMemoryStats: (userId = 'default') =>
    request(`/memory/stats?user_id=${encodeURIComponent(userId)}`),
  rememberMemory: (payload) =>
    request('/memory/remember', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};
