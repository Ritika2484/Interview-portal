import type { components, paths } from './schema'

export type Api = components['schemas']
type ApiPath = keyof paths
type Params<P extends string> = P extends `${string}{${infer Key}}${infer Rest}`
  ? Record<Key, string> & Params<Rest> : object

export function endpoint<P extends ApiPath>(path: P, ...args: P extends `${string}{${string}}${string}` ? [Params<P>] : []) {
  const params = args[0] as Record<string, string> | undefined
  return path.replace(/\{(\w+)\}/g, (_, name: string) => encodeURIComponent(params?.[name] ?? ''))
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, detail: string, public fields?: unknown) {
    super(detail)
  }
}

export function retryRead(attempt: number, error: Error) {
  return attempt < 1 && (error instanceof ApiError ? [502, 503, 504].includes(error.status) : error instanceof TypeError)
}

export function safeExternal(url: string | null | undefined) {
  if (!url) return undefined
  try {
    const parsed = new URL(url)
    if (['http:', 'https:'].includes(parsed.protocol) && !parsed.username && !parsed.password) return parsed.href
  } catch { /* An invalid citation is displayed without a link. */ }
}

type Options = { method?: 'POST' | 'PATCH' | 'DELETE'; payload?: object; signal?: AbortSignal; headers?: Record<string, string>; blob?: boolean; public?: boolean }

async function failure(response: Response) {
  const problem: Partial<Api['Problem']> = await response.json().catch(() => ({}))
  return new ApiError(response.status, problem.code ?? '', problem.detail ?? `Request failed (HTTP ${response.status}).`, problem.errors)
}

export async function request<T>(path: string, options: Options = {}): Promise<T> {
  // Pagination and file URLs may be server-generated. Accept API-relative paths only.
  const url = new URL(path, window.location.origin)
  if (!path.startsWith('/api/v1/') || url.origin !== window.location.origin || !url.pathname.startsWith('/api/v1/')) {
    throw new Error('Invalid API path.')
  }
  const headers = new Headers({ Accept: options.blob ? 'audio/mpeg' : 'application/json', ...options.headers })
  const body = options.payload instanceof FormData ? options.payload : options.payload === undefined ? undefined : JSON.stringify(options.payload)
  if (typeof body === 'string') headers.set('Content-Type', 'application/json')
  if (options.method) {
    const csrf = await request<Api['CSRF']>(endpoint('/api/v1/auth/csrf/'), { signal: options.signal, public: true })
    headers.set('X-CSRFToken', csrf.csrf_token)
  }
  const response = await fetch(path, {
    method: options.method ?? 'GET', headers, body, signal: options.signal,
    credentials: 'same-origin', cache: 'no-store', redirect: 'error',
  })
  if (!response.ok) {
    const error = await failure(response)
    if (!options.public && (error.status === 401 || error.code === 'NOT_AUTHENTICATED')) {
      window.dispatchEvent(new Event('interview:session-expired'))
    }
    throw error
  }
  if (response.status === 204) return undefined as T
  return (options.blob ? response.blob() : response.json()) as Promise<T>
}

export interface Page<T> { results: T[]; next: string | null; previous: string | null }

export function pageSearch(base: string, cursor: string) {
  if (!cursor) return ''
  const url = new URL(cursor, window.location.origin + base)
  // Django may build an absolute URL behind a proxy. Only carry its query string over.
  return url.pathname === base ? url.search : ''
}

export function isProcessing(status: string | undefined) {
  return ['pending', 'processing', 'queued', 'transcribing'].includes(status ?? '')
}

export function isFinished(status: string | undefined) {
  return ['completed', 'cancelled', 'failed'].includes(status ?? '')
}

export const interviews = endpoint('/api/v1/interviews/')
export const interview = (id: string) => endpoint('/api/v1/interviews/{id}/', { id })
export const resumes = endpoint('/api/v1/resumes/')
export const jobs = endpoint('/api/v1/job-descriptions/')
export const gaps = endpoint('/api/v1/gap-analyses/')
export const plans = endpoint('/api/v1/learning/plans/')
export const me = endpoint('/api/v1/me/')
