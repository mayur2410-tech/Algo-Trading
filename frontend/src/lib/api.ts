export interface Me {
  user: { id: string; email: string; display_name: string }
  tenant: { id: string; name: string }
  role: 'owner' | 'member'
  session_expires_at: string
  csrf_token: string
}

export interface Preference {
  id: string
  key: 'theme' | 'timezone'
  value: string
}

export interface PublicConfig {
  app_name: string
  registration_enabled: boolean
}

export interface Health {
  status: 'ok' | 'unavailable'
  checks: Record<string, 'ok' | 'unavailable'>
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly fields: Record<string, string>

  constructor(status: number, code: string, message: string, fields: Record<string, string> = {}) {
    super(message)
    this.status = status
    this.code = code
    this.fields = fields
  }
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(path, { credentials: 'same-origin', ...init })
  } catch {
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Check that it is running, then try again.')
  }
}

async function toError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => null)
  const error = body?.error
  if (!error) {
    return new ApiError(response.status, 'unexpected_response', 'The server is not responding correctly. Try again shortly.')
  }
  const fields = Object.fromEntries(
    (error.details ?? []).map((d: { field: string; message: string }) => [d.field, d.message]),
  )
  return new ApiError(response.status, error.code, error.message, fields)
}

export async function api<T>(method: string, path: string, options: { body?: unknown; csrf?: string } = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (options.csrf) headers['X-CSRF-Token'] = options.csrf
  const response = await send(`/api/v1${path}`, {
    method,
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  if (!response.ok) throw await toError(response)
  return (response.status === 204 ? undefined : await response.json()) as T
}

/** Readiness answers 503 with a useful body when a dependency is down. */
export async function fetchHealth(): Promise<Health> {
  const response = await send('/health/ready')
  const body = await response.clone().json().catch(() => null)
  if (body?.checks) return body as Health
  throw await toError(response)
}
