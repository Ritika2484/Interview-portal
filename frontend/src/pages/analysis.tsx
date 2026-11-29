import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { endpoint, gaps, isProcessing, jobs, request, resumes } from '../api/client'
import type { Api } from '../api/client'
import { job, resume, useAnalysis, useDocumentOptions, usePage } from '../queries'
import { Card, Check, Empty, ErrorState, Field, Loading, Notice, PageHeader, Pagination, SelectOptions, Status, Submit, dateLabel, form, humanize, string, useAction } from '../ui'
import { resumeCategories } from '../constants'

export function DocumentFields({ approvedOnly = false, required = false }: { approvedOnly?: boolean; required?: boolean }) {
  const { resumeList, jobList } = useDocumentOptions()
  const available = (resumeList.data?.results ?? []).filter(item => item.status === 'completed' && (!approvedOnly || item.revision > 1))
  const complete = (jobList.data?.results ?? []).filter(item => item.status === 'completed')
  return <>
    <ErrorState error={resumeList.error || jobList.error} retry={() => { void resumeList.refetch(); void jobList.refetch() }} />
    <div className="form-grid"><Field label={approvedOnly ? 'Reviewed resume' : 'Resume'}><select name="resume" required={required} disabled={resumeList.isPending}><option value="">{required ? 'Select a resume' : 'No resume'}</option>{available.map(item => <option key={item.id} value={item.id}>{item.label || `Resume · ${dateLabel(item.created_at)}`}</option>)}</select></Field>
    <Field label="Job description"><select name="job" required={required} disabled={jobList.isPending}><option value="">{required ? 'Select a job description' : 'No job description'}</option>{complete.map(item => <option key={item.id} value={item.id}>Job description · {dateLabel(item.created_at)} · {item.id.slice(0, 8)}</option>)}</select></Field></div>
    {approvedOnly && !available.length && !resumeList.isPending && <small><Link to="/resumes">Review a completed resume</Link> to make it available here.</small>}
    {required && !complete.length && !jobList.isPending && <small><Link to="/jobs">Analyze a job description</Link> to compare it with your resume.</small>}
    {(resumeList.data?.next || jobList.data?.next) && <small>Selection includes the latest page of each document list.</small>}
  </>
}

function Findings({ findings }: { findings: Api['Finding'][] }) {
  return findings.length ? <ul className="finding-list">{findings.map((finding, index) => <li key={index}><strong>{finding.value}</strong><small>{humanize(finding.category)} · {humanize(finding.source)}</small>
    {finding.evidence?.quote && <blockquote>{finding.evidence.quote}</blockquote>}</li>)}</ul> : <Empty title="No findings available" />
}

function DeleteRecord({ label, path, base, to }: { label: string; path: string; base: string; to: string }) {
  const [confirm, setConfirm] = useState(false)
  const cache = useQueryClient()
  const navigate = useNavigate()
  const action = useAction()
  return <div className="stack"><ErrorState error={action.error} />
    {confirm ? <div className="actions"><button className="danger" disabled={action.pending} onClick={() => void action.run(async () => {
      await request<void>(path, { method: 'DELETE' })
      cache.removeQueries({ queryKey: [path] })
      void cache.invalidateQueries({ queryKey: [base] })
      navigate(to, { replace: true })
    })}>Confirm deletion</button><button className="secondary" onClick={() => setConfirm(false)}>Keep {label}</button></div> :
      <button className="secondary" onClick={() => setConfirm(true)}>Delete {label}</button>}
  </div>
}

function ReviewResume({ item, path }: { item: Api['ResumeDetail']; path: string }) {
  const cache = useQueryClient()
  const action = useAction()
  const [items, setItems] = useState<Api['Correction'][]>(() =>
    (item.corrections ?? item.extracted).flatMap(finding => {
      const category = resumeCategories.find(category => category === finding.category)
      return category ? [{ category, value: finding.value, quote: finding.evidence?.quote ?? '' }] : []
    }))
  const [saved, setSaved] = useState(false)
  function change(index: number, values: Partial<Api['Correction']>) {
    setItems(current => current.map((entry, position) => position === index ? { ...entry, ...values } : entry))
  }
  return <Card title="Review resume findings">
    <form className="form" onSubmit={event => form(event, () => void action.run(async () => {
      const url = endpoint('/api/v1/resumes/{id}/review/', { id: item.id })
      const next = await request<Api['ResumeDetail']>(url, { method: 'PATCH', payload: { items: items.map(entry => ({ ...entry, quote: entry.quote?.trim() || undefined })) }, headers: { 'If-Match': `"${item.revision}"` } })
      setSaved(true)
      cache.setQueryData([path], next)
      void cache.invalidateQueries({ queryKey: [resumes] })
    }))}>
      <p>Use exact quotes to support findings. Findings without a quote are self-reported. Save the review to use it in interview preparation.</p>
      {items.map((entry, index) => <fieldset className="review-row" key={index}><legend>Finding {index + 1}</legend>
        <Field label="Category"><select value={entry.category} onChange={event => change(index, { category: event.target.value as Api['CategoryEnum'] })}><SelectOptions values={resumeCategories} /></select></Field>
        <Field label="Finding"><input required maxLength={300} value={entry.value} onChange={event => change(index, { value: event.target.value })} /></Field>
        <Field label="Exact quote"><textarea rows={2} maxLength={600} value={entry.quote} onChange={event => change(index, { quote: event.target.value })} /></Field>
        <button type="button" className="secondary small" onClick={() => setItems(current => current.filter((_, position) => position !== index))}>Remove finding {index + 1}</button>
      </fieldset>)}
      <ErrorState error={action.error} /><div className="actions"><button type="button" className="secondary" onClick={() => setItems([...items, { category: 'technical_skills', value: '', quote: '' }])}>Add finding</button><Submit pending={action.pending}>Save reviewed findings</Submit></div>
      {(saved || item.corrections) && <Notice>Reviewed resume · revision {item.revision}</Notice>}
    </form>
    {item.source_text && <details><summary>Extracted resume text</summary><pre>{item.source_text}</pre></details>}
  </Card>
}

export function ResumesPage() {
  const { id } = useParams()
  const [page, setPage] = useState('')
  const list = usePage<Api['ResumeSummary']>(resumes, page)
  const detailPath = resume(id ?? '')
  const detail = useAnalysis<Api['ResumeDetail']>(detailPath, Boolean(id))
  const action = useAction()
  const cache = useQueryClient()
  const navigate = useNavigate()
  const item = detail.data
  return <>
    <PageHeader title="Resumes" description="Upload a resume, inspect the evidence, and approve the findings you want to use in practice." />
    <div className="split">
      <Card title="Upload a resume"><form className="form" onSubmit={event => form(event, data => void action.run(async () => {
        const file = data.get('file')
        if (!(file instanceof File) || file.size === 0 || file.size > 10 * 1024 * 1024) throw new Error('Choose a nonempty PDF or DOCX up to 10 MB.')
        const saved = await request<Api['ResumeDetail']>(resumes, { method: 'POST', payload: data })
        void cache.invalidateQueries({ queryKey: [resumes] })
        navigate(`/resumes/${saved.id}`)
      }))}>
        <Field label="Resume file" hint="PDF or DOCX, up to 10 MB."><input name="file" type="file" accept=".pdf,.docx" required /></Field>
        <Field label="Label"><input name="label" maxLength={120} placeholder="Backend engineer resume" /></Field>
        <Check name="allow_external_ai" value="true">Allow the configured AI provider to analyze resume text.</Check>
        <ErrorState error={action.error} /><Submit pending={action.pending}>Upload resume</Submit>
      </form></Card>
      <Card title="Your resumes">
        {list.isPending && <Loading />}{list.error && <ErrorState error={list.error} retry={() => void list.refetch()} />}
        {list.data && <>{list.data.results.length ? <ul className="item-list">{list.data.results.map(row => <li key={row.id}><Link to={`/resumes/${row.id}`}>{row.label || `Resume · ${dateLabel(row.created_at)}`}</Link><Status value={row.id === id && item ? item.status : row.status} /></li>)}</ul> : <Empty title="No resumes uploaded" />}<Pagination data={list.data} setPage={setPage} /></>}
      </Card>
    </div>
    {id && detail.isPending && <Loading label="Loading resume" />}
    {detail.error && <ErrorState error={detail.error} retry={() => void detail.refetch()} />}
    {item && <><Card title={item.label || 'Resume analysis'}><div className="actions"><Status value={item.status} />{item.error_code && <span>{humanize(item.error_code.toLowerCase())}</span>}</div>
      {isProcessing(item.status) && <Notice>Resume analysis is running. This page updates automatically.</Notice>}
      <Findings findings={item.corrections ?? item.extracted} />
      <DeleteRecord label="resume" path={detailPath} base={resumes} to="/resumes" />
    </Card>{item.status === 'completed' && <ReviewResume item={item} path={detailPath} key={item.id} />}</>}
  </>
}

export function JobsPage() {
  const { id } = useParams()
  const [page, setPage] = useState('')
  const list = usePage<Api['JobSummary']>(jobs, page)
  const path = job(id ?? '')
  const detail = useAnalysis<Api['JobDetail']>(path, Boolean(id))
  const action = useAction()
  const cache = useQueryClient()
  const navigate = useNavigate()
  return <>
    <PageHeader title="Job descriptions" description="Save a position to identify its skills, responsibilities, and experience requirements." />
    <div className="split"><Card title="Analyze a job description"><form className="form" onSubmit={event => form(event, data => void action.run(async () => {
      const saved = await request<Api['JobDetail']>(jobs, { method: 'POST', payload: { text: string(data, 'text'), allow_external_ai: data.has('ai') } })
      void cache.invalidateQueries({ queryKey: [jobs] })
      navigate(`/jobs/${saved.id}`)
    }))}>
      <Field label="Job description"><textarea name="text" rows={8} minLength={20} maxLength={50_000} required placeholder="Paste the job description here…" /></Field>
      <Check name="ai">Allow the configured AI provider to analyze this text.</Check><ErrorState error={action.error} /><Submit pending={action.pending}>Analyze job description</Submit></form></Card>
      <Card title="Saved job descriptions">
        {list.isPending && <Loading />}{list.error && <ErrorState error={list.error} retry={() => void list.refetch()} />}
        {list.data && <>{list.data.results.length ? <ul className="item-list">{list.data.results.map(row => <li key={row.id}><Link to={`/jobs/${row.id}`}>Job · {dateLabel(row.created_at)} · {row.id.slice(0, 8)}</Link><Status value={row.id === id && detail.data ? detail.data.status : row.status} /></li>)}</ul> : <Empty title="No saved jobs" />}<Pagination data={list.data} setPage={setPage} /></>}
      </Card></div>
    {id && detail.isPending && <Loading />}{detail.error && <ErrorState error={detail.error} retry={() => void detail.refetch()} />}
    {detail.data && <Card title="Job analysis"><div className="actions"><Status value={detail.data.status} />{detail.data.error_code && humanize(detail.data.error_code.toLowerCase())}</div>
      {isProcessing(detail.data.status) && <Notice>Job analysis is running. This page updates automatically.</Notice>}
      <Findings findings={detail.data.extracted} /><details><summary>Original job description</summary><pre>{detail.data.text}</pre></details>
      <DeleteRecord label="job description" path={path} base={jobs} to="/jobs" /></Card>}
  </>
}

export function GapPage() {
  const { id } = useParams()
  const [page, setPage] = useState('')
  const list = usePage<Api['GapOutput']>(gaps, page)
  const path = endpoint('/api/v1/gap-analyses/{id}/', { id: id ?? '' })
  const detail = useQuery({ queryKey: [path], enabled: Boolean(id), queryFn: ({ signal }) => request<Api['GapOutput']>(path, { signal }) })
  const action = useAction()
  const cache = useQueryClient()
  const navigate = useNavigate()
  const summary = detail.data?.summary

  return <>
    <PageHeader title="Skill gaps" description="Compare resume evidence against the skills a job description asks for." />
    <div className="split"><Card title="Compare documents"><form className="form" onSubmit={event => form(event, data => void action.run(async () => {
      const difference = await request<Api['GapOutput']>(gaps, { method: 'POST', payload: { resume_id: string(data, 'resume'), job_description_id: string(data, 'job') } })
      void cache.invalidateQueries({ queryKey: [gaps] })
      navigate(`/skill-gaps/${difference.id}`)
    }))}><DocumentFields required /><ErrorState error={action.error} /><Submit pending={action.pending}>Compare skills</Submit></form></Card>
    <Card title="Saved comparisons">{list.isPending && <Loading />}{list.error && <ErrorState error={list.error} retry={() => void list.refetch()} />}
      {list.data && <>{list.data.results.length ? <ul className="item-list">{list.data.results.map(row => <li key={row.id}><Link to={`/skill-gaps/${row.id}`}>Comparison · {dateLabel(row.created_at)}</Link><span>{row.summary.coverage_percent === null ? 'Coverage unavailable' : `${row.summary.coverage_percent}% evidenced`}</span></li>)}</ul> : <Empty title="No saved comparisons" />}<Pagination data={list.data} setPage={setPage} /></>}
    </Card></div>
    {id && detail.isPending && <Loading />}{detail.error && <ErrorState error={detail.error} retry={() => void detail.refetch()} />}
    {summary && <Card title="Evidence comparison">{summary.coverage_percent !== null && <p><strong>{summary.coverage_percent}%</strong> required skills evidenced</p>}<p>{summary.explanation}</p>
      <ul className="finding-list">{summary.items.map((match, index) => <li key={index}><div className="actions"><strong>{match.skill}</strong><Status value={match.state} /><span>{humanize(match.priority)}</span></div><blockquote>{match.job_evidence.quote}</blockquote>{match.resume_evidence?.evidence?.quote && <blockquote>{match.resume_evidence.evidence.quote}</blockquote>}</li>)}</ul>
      {summary.preparation_topics.length > 0 && <><h3>Preparation topics</h3><ul>{summary.preparation_topics.map((item, index) => <li key={index}>{item.skill} · {humanize(item.topic)}</li>)}</ul></>}
      {summary.experience_requirements.length > 0 && <><h3>Experience requirements</h3><ul>{summary.experience_requirements.map((requirement, index) => <li key={index}>{requirement.value}</li>)}</ul></>}
      <DeleteRecord label="comparison" path={path} base={gaps} to="/skill-gaps" /></Card>}
  </>
}
