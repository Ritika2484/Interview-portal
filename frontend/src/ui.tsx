import type { FormEvent, ReactElement, ReactNode } from 'react'
import { cloneElement, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertCircle, Inbox, LoaderCircle } from 'lucide-react'
import { ApiError, safeExternal } from './api/client'
import type { Api, Page } from './api/client'

export function humanize(value: string) {
  return value.replace(/_/g, ' ').replace(/^(.)/, char => char.toUpperCase())
}

export function dateLabel(value: string | null | undefined) {
  return value ? new Date(value.length === 10 ? `${value}T00:00:00` : value).toLocaleDateString(undefined, { dateStyle: 'medium' }) : '—'
}

export function PageHeader({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return <header className="page-head"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{action}</header>
}

export function Card({ children, title, className = '' }: { children: ReactNode; title?: string; className?: string }) {
  return <section className={`card ${className}`}>{title && <h2>{title}</h2>}{children}</section>
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><Inbox aria-hidden size={24} /><h3>{title}</h3>{children}</div>
}

export function Loading({ label = 'Loading' }: { label?: string }) {
  return <div className="skeletons" role="status" aria-label={label}><span className="sr-only">{label}</span><i/><i/><i/></div>
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null
  const detail = error instanceof TypeError ? 'Could not reach the server. Check your connection and try again.'
    : error instanceof Error ? error.message : 'The request could not be completed.'
  const fields = error instanceof ApiError && error.fields && typeof error.fields === 'object'
    ? Object.entries(error.fields).flatMap(([name, message]) => Array.isArray(message) && message.every(item => typeof item === 'string')
      ? [`${humanize(name)} · ${message.join(' ')}`] : []) : []
  return <div className="notice error" role="alert"><AlertCircle aria-hidden size={18} /><div>{detail}{fields.length > 0 && <ul>{fields.map(item => <li key={item}>{item}</li>)}</ul>}{retry && <button className="small secondary" onClick={retry}>Try again</button>}</div></div>
}

export function Notice({ children }: { children: ReactNode }) {
  return <div className="notice" role="status">{children}</div>
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactElement<{ id?: string; 'aria-describedby'?: string }> }) {
  const id = useId()
  return <div className="field"><label htmlFor={id}>{label}</label>
    {cloneElement(children, { id, 'aria-describedby': hint ? `${id}-hint` : undefined })}
    {hint && <small id={`${id}-hint`}>{hint}</small>}
  </div>
}

export function Check({ children, ...props }: React.ComponentProps<'input'> & { children: ReactNode }) {
  return <label className="check"><input {...props} type="checkbox" /><span>{children}</span></label>
}

export function Status({ value = 'unknown' }: { value?: string }) {
  return <span className={`status ${['completed', 'ready', 'scored', 'confirmed', 'matched', 'strength'].includes(value) ? 'good' : ['failed', 'cancelled', 'unavailable'].includes(value) ? 'bad' : ''}`}>{humanize(value)}</span>
}

export function Submit({ children, pending, disabled, className = 'primary' }: { children: ReactNode; pending?: boolean; disabled?: boolean; className?: string }) {
  return <button type="submit" className={className} disabled={pending || disabled}>{pending && <LoaderCircle className="spin" size={16} aria-hidden />} {children}</button>
}

export function Pagination({ data, setPage }: { data: Page<unknown>; setPage: (cursor: string) => void }) {
  return (data.next || data.previous) && <nav className="pagination" aria-label="Pages">
    <button className="secondary small" disabled={!data.previous} onClick={() => data.previous && setPage(data.previous)}>Previous</button>
    <button className="secondary small" disabled={!data.next} onClick={() => data.next && setPage(data.next)}>Next</button>
  </nav>
}

export function SelectOptions({ values }: { values: readonly string[] }) {
  return values.map(value => <option key={value} value={value}>{humanize(value)}</option>)
}

export function Citation({ source }: { source: Api['CitationOutput'] | Api['RetrievedSourceOutput'] }) {
  const url = safeExternal(source.source_url)
  return <li className="citation">{url ? <a href={url} target="_blank" rel="noopener noreferrer">{source.title}</a> : <strong>{source.title}</strong>}
    <small>{[source.section, source.version, source.license, source.current === false ? 'Archived' : null].filter(Boolean).join(' · ')}</small>
    {'quote' in source && source.quote && <blockquote>{source.quote}</blockquote>}</li>
}

export function Progress({ value, max, label }: { value: number; max: number; label: string }) {
  return <div className="progress"><span>{label}</span><progress aria-label={label} value={value} max={Math.max(max, 1)} /></div>
}

export function useAction() {
  const running = useRef(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>()
  async function run(action: () => Promise<void>) {
    if (running.current) return
    running.current = true
    setPending(true)
    setError(undefined)
    try { await action() } catch (problem) { setError(problem) } finally {
      running.current = false
      setPending(false)
    }
  }
  return { pending, error, run }
}

export function form<T>(event: FormEvent<HTMLFormElement>, handler: (data: FormData) => T) {
  event.preventDefault()
  return handler(new FormData(event.currentTarget))
}

export const string = (data: FormData, key: string) => String(data.get(key) ?? '').trim()
export const password = (data: FormData, key = 'password') => String(data.get(key) ?? '')

export function Missing() {
  return <Card><Empty title="Page not found"><Link className="secondary" to="/">Home</Link></Empty></Card>
}
