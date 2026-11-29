import { lazy, Suspense, useEffect, useState } from 'react'
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { BookOpen, ChartNoAxesColumn, ClipboardList, FileText, Mic } from 'lucide-react'
import { endpoint, interviews, isFinished, isProcessing, me, plans, request, resumes, safeExternal } from '../api/client'
import type { Api } from '../api/client'
import { useAuth } from '../auth'
import { difficulties, knowledgeTopics } from '../constants'
import { useAnalysis, usePage } from '../queries'
import { Card, Check, Empty, ErrorState, Field, Loading, Notice, PageHeader, Pagination, Progress, SelectOptions, Status, Submit, dateLabel, form, humanize, password, string, useAction } from '../ui'
import { ProfilePage } from './account'

const ScoreChart = lazy(() => import('./ScoreChart'))

export function Dashboard() {
  const { user } = useAuth()
  const sessions = usePage<Api['SessionListOutput']>(interviews)
  const documents = usePage<Api['ResumeSummary']>(resumes)
  const learning = usePage<Api['PlanOutput']>(plans)
  const firstName = user?.profile.display_name.trim().split(/\s+/)[0]
  const activePlan = learning.data?.results.find(plan => plan.active)
  const recent = sessions.data?.results.slice(0, 5) ?? []
  return <>
    <PageHeader title={firstName ? `Welcome, ${firstName}` : 'Your practice dashboard'} description={user?.profile.target_job_role ? `Preparing for ${user.profile.target_job_role}` : 'Choose a target role and start preparing.'} />
    <section className="dashboard-hero"><div><h2>Ready for a practice interview?</h2><p>Choose a role, difficulty, and question count. Answer by text or voice.</p><Link className="primary" to="/interviews/new"><Mic size={18} aria-hidden /> Start an interview</Link></div><div className="hero-wave" aria-hidden="true"><i/><i/><i/><i/><i/><i/><i/><i/><i/></div></section>
    <div className="link-grid">
      {([
        ['/resumes', 'Resume analysis', FileText, documents.data?.results.length ? 'Review your uploaded resumes' : 'Upload a resume'],
        ['/learning', 'Learning roadmap', BookOpen, activePlan ? `${activePlan.completed_tasks} tasks completed` : 'Build a study plan'],
        ['/analytics', 'Performance analytics', ChartNoAxesColumn, 'Explore your scored practice'],
      ] as const).map(([url, label, Icon, detail]) => <Link className="tile" to={url} key={url}><Icon aria-hidden /><strong>{label}</strong><small>{detail}</small></Link>)}
    </div>
    <Card title="Recent interviews"><ErrorState error={sessions.error} retry={() => void sessions.refetch()} />{sessions.isPending && <Loading />}
      {sessions.data && (recent.length ? <ul className="item-list">{recent.map(item => <li key={item.id}><div><strong>{item.configuration.job_role}</strong><small>{humanize(item.configuration.interview_type)} · {dateLabel(item.created_at)}</small></div>
        <div className="actions"><Status value={item.status} /><Link to={`/interviews/${item.id}/${isFinished(item.status) ? 'feedback' : user?.profile.interview_preferences.modality ?? 'text'}`}>{isFinished(item.status) ? 'View feedback' : 'Open interview'}</Link></div>
      </li>)}</ul> : <Empty title="No practice sessions yet"><ClipboardList size={18} aria-hidden /><Link to="/interviews/new">Set up your first interview</Link></Empty>)}
      {recent.length > 0 && <Link to="/interviews">View history</Link>}
    </Card>
  </>
}

export function AnalyticsPage() {
  const list = usePage<Api['SessionListOutput']>(interviews)
  const progressPath = endpoint('/api/v1/learning/progress/')
  const progress = useQuery({ queryKey: [progressPath], queryFn: ({ signal }) => request<Api['ProgressOutput']>(progressPath, { signal }) })
  const [cohort, setCohort] = useState('')
  const completed = list.data?.results.filter(item => item.status === 'completed').slice(0, 12) ?? []
  const summaries = useQueries({ queries: completed.map(item => {
    const path = endpoint('/api/v1/interviews/{id}/feedback/', { id: item.id })
    return { queryKey: [path], queryFn: ({ signal }: { signal: AbortSignal }) => request<Api['SessionFeedbackOutput']>(path, { signal }) }
  }) })
  const data = completed.flatMap((item, index) => {
    const summary = summaries[index]?.data
    if (!summary || summary.average_score === null || !summary.rubric_version) return []
    const category = `${humanize(item.configuration.interview_type)} · ${humanize(item.configuration.difficulty)} · ${summary.rubric_version}`
    return [{ id: item.id, date: dateLabel(item.ended_at), role: item.configuration.job_role, score: Number(summary.average_score), category, answers: summary.scored_answers }]
  })
  const categories = [...new Set(data.map(item => item.category))]
  const selected = categories.includes(cohort) ? cohort : categories[0]
  const chart = data.filter(item => item.category === selected).reverse()
  const waiting = list.isPending || summaries.some(summary => summary.isPending)
  return <>
    <PageHeader title="Performance analytics" description="Track scored practice and topic progress over time." />
    <Card title="Interview scores">
      <p>Scores use a 0–100 rubric. Compare the same interview type, difficulty, and rubric version. The chart samples up to 12 completed interviews from the latest history page.</p>
      <ErrorState error={list.error} retry={() => void list.refetch()} />
      {summaries.some(summary => summary.error) && <ErrorState error={new Error('Some interview scores could not be loaded.')} retry={() => summaries.forEach(summary => { if (summary.error) void summary.refetch() })} />}
      {waiting && <Loading label="Loading interview scores" />}
      {!waiting && !chart.length && <Empty title="No scored interviews in this sample"><Link to="/interviews">View interview history</Link></Empty>}
      {chart.length > 0 && <>
        <Field label="Scoring cohort"><select value={selected} onChange={event => setCohort(event.target.value)}>{categories.map(value => <option key={value} value={value}>{value}</option>)}</select></Field>
        <Suspense fallback={<Loading label="Loading score chart" />}><ScoreChart data={chart} /></Suspense>
        <div className="table-wrap"><table><caption>Scored interview sessions</caption><thead><tr><th scope="col">Date</th><th scope="col">Interview</th><th scope="col">Rubric score / 100</th><th scope="col">Scored answers</th></tr></thead>
          <tbody>{chart.map(row => <tr key={row.id}><td>{row.date}</td><td><Link to={`/interviews/${row.id}/feedback`}>{row.role}</Link></td><td>{row.score}</td><td>{row.answers}</td></tr>)}</tbody></table></div>
      </>}
    </Card>
    <Card title="Topic progress">
      {progress.isPending && <Loading />}{progress.error && <ErrorState error={progress.error} retry={() => void progress.refetch()} />}
      {progress.data && (progress.data.topics.length ? <ul className="finding-list">{progress.data.topics.map(topic => <li key={topic.key}><div className="actions"><strong>{topic.label}</strong><Status value={topic.assessment_state} /></div><small>{topic.samples} comparable assessments{topic.cohort ? ` · ${humanize(topic.cohort.difficulty)} · ${topic.cohort.rubric_version}` : ''}</small>
        {topic.average !== null && <Progress value={Number(topic.average)} max={100} label={`Average rubric score ${topic.average}/100`} />}</li>)}</ul> : <Empty title="No topic assessments yet" />)}
    </Card>
  </>
}

export function PrivacyPage() {
  const { user, signOut } = useAuth()
  const action = useAction()
  const [mode, setMode] = useState<'account' | 'personal-data'>()
  const navigate = useNavigate()
  return <>
    <PageHeader title="Settings & privacy" description={user?.email} />
    <ProfilePage />
    <Card title="Session security"><p>Sign out from all browser sessions for this account.</p>
      <button className="secondary" disabled={action.pending} onClick={() => void action.run(async () => { await signOut(true); navigate('/login') })}>Sign out everywhere</button>
      {!mode && <ErrorState error={action.error} />}
    </Card>
    <Card title="Delete personal data">
      <p>Delete your preparation data and keep your account, or request deletion of the account and its data. Both actions sign you out.</p>
      <div className="actions"><button className="secondary" disabled={action.pending} onClick={() => setMode('personal-data')}>Delete preparation data</button>
        <button className="danger" disabled={action.pending} onClick={() => setMode('account')}>Delete account</button></div>
      {mode && <form className="form" onSubmit={event => form(event, data => void action.run(async () => {
        await request<void>(endpoint('/api/v1/auth/reauthenticate/'), { method: 'POST', payload: { password: password(data) }, public: true })
        const deletion = await request<Api['DeletionOutput']>(mode === 'account' ? me : endpoint('/api/v1/me/personal-data/'), { method: 'DELETE', payload: { confirmation: `delete-${mode}` } })
        // A receipt authenticates status checks. Keep it in memory through route navigation only.
        setDeletionReceipt(deletion.id, deletion.receipt)
        navigate(`/privacy-requests/${deletion.id}`, { replace: true, state: null })
      }))}>
        <Field label="Current password"><input name="password" type="password" autoComplete="current-password" required /></Field>
        <Check required>I confirm deletion of {mode === 'account' ? 'my account and its data' : 'my preparation data'}.</Check>
        <ErrorState error={action.error} /><div className="actions"><Submit className="danger" pending={action.pending}>Confirm deletion</Submit>
          <button type="button" className="secondary" disabled={action.pending} onClick={() => setMode(undefined)}>Cancel</button></div>
      </form>}
    </Card>
  </>
}

let latestReceipt: { id: string; value: string } | undefined
function setDeletionReceipt(id: string, value: string) { latestReceipt = { id, value } }

export function ReceiptPage() {
  const { id = '' } = useParams()
  const { pathname } = useLocation()
  const { clearSession } = useAuth()
  const [receipt, setReceipt] = useState(() => latestReceipt?.id === id ? latestReceipt.value : '')
  const [draft, setDraft] = useState(receipt)
  const [attempt, setAttempt] = useState(0)
  const action = useAction()
  useEffect(() => {
    if (latestReceipt?.id === id) {
      latestReceipt = undefined
      clearSession()
    }
  }, [id, clearSession])
  const query = useQuery({
    queryKey: ['deletion-status', id, attempt], enabled: Boolean(receipt), gcTime: 0,
    queryFn: ({ signal }) => request<Api['DeletionStatus']>(endpoint('/api/v1/privacy-requests/{id}/', { id }), {
      signal, public: true, headers: { 'X-Deletion-Receipt': receipt },
    }),
    refetchInterval: query => query.state.error || query.state.data?.completed_at ? false : 5000,
  })
  return <div className="auth-panel"><Card><PageHeader title="Deletion request" />
    <p>Save the page address and receipt in a private place to check the request later.</p><p className="muted">{pathname}</p>
    <form className="form" onSubmit={event => form(event, () => {
      if (draft.trim() === receipt) void query.refetch()
      else { setReceipt(draft.trim()); setAttempt(attempt + 1) }
    })}>
      <Field label="Deletion receipt"><input type="password" autoComplete="off" value={draft} required onChange={event => setDraft(event.target.value)} /></Field>
      <div className="actions"><Submit>Check status</Submit>{draft && <button type="button" className="secondary" onClick={() => void action.run(() => navigator.clipboard.writeText(draft))}>Copy receipt</button>}</div>
      <ErrorState error={action.error || query.error} />
    </form>
    {receipt && query.isPending && <Loading />}
    {query.data && <Notice>{humanize(query.data.kind)} deletion · {humanize(query.data.state)}{query.data.completed_at && ` · ${dateLabel(query.data.completed_at)}`}</Notice>}
    <Link to="/login">Return to sign in</Link>
  </Card></div>
}

const knowledge = endpoint('/api/v1/admin/knowledge/documents/')

export function AdminPage() {
  const { id } = useParams()
  const [page, setPage] = useState('')
  const [confirm, setConfirm] = useState(false)
  const detailUrl = endpoint('/api/v1/admin/knowledge/documents/{id}/', { id: id ?? '' })
  const list = usePage<Api['DocumentOutput']>(knowledge, page, true)
  const detail = useAnalysis<Api['DocumentOutput']>(detailUrl, Boolean(id))
  const action = useAction()
  const update = useAction()
  const cache = useQueryClient()
  const navigate = useNavigate()
  const item = detail.data
  return <>
    <PageHeader title="Knowledge base" description="Ingest reviewed, licensed material for retrieval and interview feedback." />
    <div className="split"><Card title="Ingest a document"><form className="form" onSubmit={event => form(event, data => void action.run(async () => {
      const payload: Api['IngestionInput'] = {
        key: string(data, 'key'), version: string(data, 'version'), title: string(data, 'title'), license: string(data, 'license'),
        topic: string(data, 'topic') as Api['KnowledgeTopicEnum'], difficulty: string(data, 'difficulty') as Api['ExperienceDifficultyEnum'] | '',
        kind: string(data, 'kind') as Api['KnowledgeSourceKindEnum'], source_url: string(data, 'source'), related_url: string(data, 'related'),
        content: string(data, 'content'), approved: data.has('approval'),
      }
      const saved = await request<Api['DocumentOutput']>(knowledge, { method: 'POST', payload })
      void cache.invalidateQueries({ queryKey: [knowledge] })
      setConfirm(false)
      navigate(`/admin/knowledge/${saved.id}`)
    }))}>
      <Field label="Title"><input name="title" required maxLength={200} /></Field>
      <div className="form-grid"><Field label="Document key"><input name="key" pattern="[a-z0-9][a-z0-9_\u002D]{0,99}" required maxLength={100} /></Field>
        <Field label="Version"><input name="version" required maxLength={60} /></Field>
        <Field label="Topic"><select name="topic"><SelectOptions values={knowledgeTopics} /></select></Field>
        <Field label="Difficulty"><select name="difficulty"><option value="">Any difficulty</option><SelectOptions values={difficulties} /></select></Field>
        <Field label="Source type"><select name="kind"><SelectOptions values={['documentation', 'question', 'reference_answer', 'education']} /></select></Field>
        <Field label="License"><input name="license" maxLength={100} required /></Field></div>
      <Field label="Source URL"><input name="source" type="url" maxLength={500} /></Field><Field label="Related URL"><input name="related" type="url" maxLength={500} /></Field>
      <Field label="Document content"><textarea name="content" required rows={7} maxLength={96000} /></Field>
      <Check name="approval" required>I reviewed this source, confirmed its license permits this use, and removed private data.</Check>
      <ErrorState error={action.error} /><Submit pending={action.pending}>Ingest document</Submit>
    </form></Card><Card title="Indexed documents">
      {list.isPending && <Loading />}{list.error && <ErrorState error={list.error} retry={() => void list.refetch()} />}
      {list.data && <>{list.data.results.length ? <ul className="item-list">{list.data.results.map(row => <li key={row.id}><div><Link onClick={() => setConfirm(false)} to={`/admin/knowledge/${row.id}`}>{row.title}</Link><small>{row.version} · {humanize(row.topic)} · {row.is_current ? 'Current' : 'Archived'}</small></div><Status value={row.status} /></li>)}</ul> : <Empty title="No knowledge documents" />}
        <Pagination data={list.data} setPage={setPage} /></>}
    </Card></div>
    {id && detail.isPending && <Loading />}{detail.error && <ErrorState error={detail.error} retry={() => void detail.refetch()} />}
    {item && <Card title={item.title}><div className="actions"><Status value={item.status} /><span>Version {item.version} · revision {item.revision} · {item.license}</span></div>
      {isProcessing(item.status) && <Notice>Indexing in progress.</Notice>}
      {item.error_code && <p>{humanize(item.error_code.toLowerCase())}</p>}
      {safeExternal(item.source_url) && <a href={safeExternal(item.source_url)} target="_blank" rel="noopener noreferrer">Approved source</a>}
      <div className="actions"><button className="secondary" disabled={update.pending || isProcessing(item.status)} onClick={() => void update.run(async () => {
        const saved = await request<Api['DocumentOutput']>(endpoint('/api/v1/admin/knowledge/documents/{id}/reindex/', { id: item.id }), { method: 'POST', payload: {} })
        cache.setQueryData([detailUrl], saved)
        void cache.invalidateQueries({ queryKey: [knowledge] })
      })}>Re-index document</button>
      {confirm ? <><button className="danger" disabled={update.pending} onClick={() => void update.run(async () => {
        await request<void>(detailUrl, { method: 'DELETE' })
        void cache.invalidateQueries({ queryKey: [knowledge] })
        setConfirm(false)
        navigate('/admin/knowledge', { replace: true })
      })}>Confirm document deletion</button><button className="secondary" onClick={() => setConfirm(false)}>Keep document</button></> : <button className="secondary" onClick={() => setConfirm(true)}>Delete document</button>}</div>
      <ErrorState error={update.error} />
    </Card>}
  </>
}
