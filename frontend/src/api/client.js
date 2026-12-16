// Every call to the backend goes through here. The paths match
// backend/app/main.py; see http://localhost:8000/docs for the JSON shapes.

const TOKEN_KEY = 'solarcast.token'

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    // Storage blocked (e.g. private window): the session lasts until reload.
  }
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

// Set by AuthProvider: what to do when the backend says the session is invalid.
let onUnauthorized = () => {}
export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler
}

async function request(method, path, body) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  let response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'Sem ligação ao servidor. O backend está a correr?')
  }

  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401 && token) onUnauthorized()
    throw new ApiError(response.status, errorMessage(data, response.status))
  }
  return data
}

function errorMessage(data, status) {
  const detail = data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return `Dados inválidos: ${detail.map((e) => e.msg).join('; ')}`
  if (status === 502 || status === 504) return 'Sem ligação ao servidor. O backend está a correr?'
  return `Erro ${status}`
}

const query = (params) => new URLSearchParams(params).toString()

export const api = {
  login: (username, password) => request('POST', '/auth/login', { username, password }),
  signup: (data) => request('POST', '/auth/signup', data),
  logout: () => request('POST', '/auth/logout'),

  me: () => request('GET', '/me'),
  updateMe: (data) => request('PUT', '/me', data),

  dashboard: () => request('GET', '/dashboard'),

  searchAppliances: (q, type, limit) =>
    request('GET', `/appliances/search?${query({ q, appliance_type: type, limit })}`),
  myAppliances: () => request('GET', '/me/appliances'),
  addAppliance: (registrationNumber, name) =>
    request('POST', '/me/appliances', { registration_number: registrationNumber, name }),
  renameAppliance: (id, name, usesPerWeek) =>
    request('PUT', `/me/appliances/${id}`, { name, uses_per_week: usesPerWeek }),

  removeAppliance: (id) => request('DELETE', `/me/appliances/${id}`),

  currentWeek: () => request('GET', '/weeks/current'),
  selection: (weekStart) => request('GET', `/weeks/${weekStart}/selection`),
  saveSelection: (weekStart, items) => request('PUT', `/weeks/${weekStart}/selection`, { items }),
  weekRecommendations: (weekStart) => request('GET', `/weeks/${weekStart}/recommendations`),
  makeRecommendations: (weekStart) => request('POST', `/weeks/${weekStart}/recommendations`),
  decide: (id, decision) => request('POST', `/recommendations/${id}/decision`, { decision }),

  day: (date) => request('GET', `/days/${date}`),
  refreshDay: (date) => request('POST', `/days/${date}/refresh`),
  answerSuggestion: (date, accept) => request('POST', `/days/${date}/suggestion`, { accept }),

  history: (start, end) => request('GET', `/history?${query({ start, end })}`),
  historyDay: (date) => request('GET', `/history/${date}`),
}
