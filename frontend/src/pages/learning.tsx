import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { endpoint, plans, request } from '../api/client'
import type { Api } from '../api/client'
import { useAuth } from '../auth'
import { usePage } from '../queries'
import { Card, Check, Citation, Empty, ErrorState, Field, Loading, Notice, PageHeader, Pagination, Progress, Status, Submit, dateLabel, form, humanize, string, useAction } from '../ui'
import { DocumentFields } from './analysis'

function Roadmap({ id }: { id: string }) {
  const cache = useQueryClient()
  const action = useAction()
  const completion = useAction()
  const [day, setDay] = useState(0)
  const detailUrl = endpoint('/api/v1/learning/plans/{id}/', { id })
  const tasksUrl = endpoint('/api/v1/learning/plans/{id}/tasks/', { id })
  const recUrl = endpoint('/api/v1/learning/plans/{id}/recommendations/', { id })
  const detail = useQuery({
    queryKey: [detailUrl], queryFn: ({ signal }) => request<Api['PlanOutput']>(detailUrl, { signal }),
    refetchInterval: result => ['queued', 'processing'].includes(result.state.data?.coaching_status ?? '') ? 3000 : false,
  })
  const tasks = useQuery({ queryKey: [tasksUrl], queryFn: ({ signal }) => request<Api['TaskOutput'][]>(tasksUrl, { signal }) })
  const recommendations = useQuery({
    queryKey: [recUrl, detail.data?.revision, detail.data?.coaching_status], enabled: Boolean(detail.data),
    queryFn: ({ signal }) => request<Api['RecommendationOutput'][]>(recUrl, { signal }),
  })
  const plan = detail.data
  const filtered = tasks.data?.filter(item => !day || item.day === day) ?? []
  const days = [...new Set(tasks.data?.map(item => item.day))].sort((a, b) => a - b)

  return <>{detail.isPending && <Loading />}{detail.error && <ErrorState error={detail.error} retry={() => void detail.refetch()} />}
    {plan && <Card title={`${plan.target_role} · ${plan.duration_days} days`}>
      <div className="actions"><Status value={plan.active ? 'active' : 'archived'} /><span>{dateLabel(plan.starts_on)} – {dateLabel(plan.ends_on)} · {plan.timezone}</span></div>
      {tasks.data && <Progress value={plan.completed_tasks} max={tasks.data.length} label={`${plan.completed_tasks} of ${tasks.data.length} tasks completed`} />}
      {plan.needs_refresh && <Notice>New interview evidence is available. Refresh to update future tasks.</Notice>}
      {plan.allow_external_ai && plan.coaching_status && <p>AI study coaching · {humanize(plan.coaching_status)}</p>}
      {plan.active && <div className="actions"><button className="secondary" disabled={action.pending} onClick={() => void action.run(async () => {
        const updated = await request<Api['PlanOutput']>(endpoint('/api/v1/learning/plans/{id}/refresh/', { id }), { method: 'POST', payload: {} })
        cache.setQueryData([detailUrl], updated)
        void cache.invalidateQueries({ queryKey: [tasksUrl] })
        void cache.invalidateQueries({ queryKey: [recUrl] })
        void cache.invalidateQueries({ queryKey: [plans] })
      })}>Refresh plan</button><ErrorState error={action.error} /></div>}
    </Card>}
    {plan && <div className="split"><Card title="Study tasks">
      {tasks.isPending && <Loading />}{tasks.error && <ErrorState error={tasks.error} retry={() => void tasks.refetch()} />}
      {days.length > 0 && <Field label="Study day"><select value={day} onChange={event => setDay(Number(event.target.value))}><option value={0}>All scheduled days</option>
        {days.map(value => <option key={value} value={value}>Day {value}</option>)}</select></Field>}
      <ErrorState error={completion.error} />
      {tasks.data && !filtered.length && <Empty title="No tasks scheduled" />}
      <ul className="item-list">{filtered.map(task => <li key={task.id}><Check checked={Boolean(task.completed_at)} disabled={!plan.active || completion.pending}
        onChange={event => {
          const completed = event.target.checked
          void completion.run(async () => {
            const next = await request<Api['TaskOutput']>(endpoint('/api/v1/learning/plans/{id}/tasks/{task_id}/', { id, task_id: task.id }), { method: 'PATCH', payload: { completed } })
            cache.setQueryData<Api['TaskOutput'][]>([tasksUrl], current => current?.map(entry => entry.id === next.id ? next : entry))
            void cache.invalidateQueries({ queryKey: [detailUrl] })
            void cache.invalidateQueries({ queryKey: [plans] })
          })
        }}><strong>{task.activity}</strong><small>Day {task.day} · {dateLabel(task.scheduled_for)} · {humanize(task.kind)}</small></Check></li>)}</ul>
    </Card><Card title="Practice recommendations">
      {recommendations.isPending && <Loading />}{recommendations.error && <ErrorState error={recommendations.error} retry={() => void recommendations.refetch()} />}
      {recommendations.data?.length === 0 && <Empty title="No recommendations yet" />}
      <ul className="finding-list">{recommendations.data?.map(rec => <li key={rec.id}><strong>{rec.skill.label}</strong><Status value={rec.assessment_state} />
        <p>{rec.explanation}</p>{rec.coaching?.explanation && <p>{rec.coaching.explanation}</p>}{rec.coaching?.activity && <p>{rec.coaching.activity}</p>}
        {rec.practice_question && <blockquote>{rec.practice_question}</blockquote>}
        {(rec.practice_source || rec.resource) && <ul>{rec.practice_source && <Citation source={rec.practice_source} />}{rec.resource?.chunk_id !== rec.practice_source?.chunk_id && rec.resource && <Citation source={rec.resource} />}</ul>}
        {rec.evidence && <details><summary>Recommendation evidence</summary><p>{rec.evidence.progress.samples} comparable assessments</p>
          <ul>{Object.entries(rec.evidence.priority_factors).map(([factor, value]) => <li key={factor}>{humanize(factor)} · {value}</li>)}</ul>
          {rec.skill.prerequisites.length > 0 && <p>Prerequisites: {rec.skill.prerequisites.map(humanize).join(', ')}</p>}
          <ul>{rec.evidence.progress.observations.map(item => <li key={item.session_id}><Link to={`/interviews/${item.session_id}/feedback`}>{dateLabel(item.ended_at)} interview</Link> · {item.score}/100</li>)}</ul>
        </details>}</li>)}</ul>
    </Card></div>}
  </>
}

export function LearningPage() {
  const { id } = useParams()
  const { user } = useAuth()
  const cache = useQueryClient()
  const action = useAction()
  const navigate = useNavigate()
  const [page, setPage] = useState('')
  const list = usePage<Api['PlanOutput']>(plans, page)
  const active = list.data?.results.find(plan => plan.active)?.id
  return <><PageHeader title="Learning roadmap" description="Build a study schedule with practice questions, sources, and spaced review." />
    <div className="split"><Card title="Create a learning plan"><form className="form" onSubmit={event => form(event, data => void action.run(async () => {
      const payload: Api['PlanInput'] = {
        duration_days: Number(data.get('days')) as Api['DurationDaysEnum'], target_role: string(data, 'role'),
        resume_id: string(data, 'resume') || null, job_description_id: string(data, 'job') || null, allow_external_ai: data.has('ai'),
      }
      const result = await request<Api['PlanOutput']>(plans, { method: 'POST', payload })
      void cache.invalidateQueries({ queryKey: [plans] })
      navigate(`/learning/${result.id}`)
    }))}>
      <div className="form-grid"><Field label="Target role"><input name="role" defaultValue={user?.profile.target_job_role} maxLength={200} required /></Field>
        <Field label="Study duration"><select name="days" defaultValue="14"><option value="7">7 days</option><option value="14">14 days</option><option value="30">30 days</option></select></Field></div>
      <DocumentFields approvedOnly />
      <Check name="ai">Allow the configured AI provider to generate study coaching.</Check>
      <ErrorState error={action.error} /><Submit pending={action.pending}>Create learning plan</Submit>
    </form></Card>
    <Card title="Saved plans">{list.isPending && <Loading />}{list.error && <ErrorState error={list.error} retry={() => void list.refetch()} />}
      {list.data && <>{list.data.results.length ? <ul className="item-list">{list.data.results.map(item => <li key={item.id}><Link to={`/learning/${item.id}`}>{item.target_role} · {item.duration_days} days</Link><Status value={item.active ? 'active' : 'archived'} /></li>)}</ul> : <Empty title="No learning plans yet" />}
        <Pagination data={list.data} setPage={setPage} /></>}
    </Card></div>
    {(id || active) && <Roadmap key={id ?? active} id={(id ?? active)!} />}
  </>
}
