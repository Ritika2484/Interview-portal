import { useEffect, useState } from 'react'
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, endpoint, interview, interviews, isFinished, request } from '../api/client'
import type { Api } from '../api/client'
import { useAuth } from '../auth'
import { answerDraftKey, readDraft, writeDraft } from '../drafts'
import { usePage } from '../queries'
import { difficulties, interviewTypes, knowledgeTopics } from '../constants'
import { Card, Check, Citation, Empty, ErrorState, Field, Loading, Notice, PageHeader, Pagination, Progress, SelectOptions, Status, Submit, dateLabel, form, humanize, string, useAction } from '../ui'
import { DocumentFields } from './analysis'
import { VoiceTurn } from './voice'

export function InterviewSetup() {
  const { user } = useAuth()
  const cache = useQueryClient()
  const action = useAction()
  const navigate = useNavigate()
  const profile = user?.profile
  return <><PageHeader title="Set up a mock interview" description="Choose what you want to practice and how you want to answer." />
    <Card title="Interview configuration"><form className="form" onSubmit={event => form(event, data => void action.run(async () => {
      const payload: Omit<Api['SessionInput'], 'token_budget'> = {
        job_role: string(data, 'role'), interview_type: string(data, 'type') as Api['InterviewTypeEnum'],
        difficulty: string(data, 'difficulty') as Api['ExperienceDifficultyEnum'],
        duration_minutes: Number(data.get('duration')), question_count: Number(data.get('count')),
        knowledge_topic: (string(data, 'topic') || undefined) as Api['KnowledgeTopicEnum'] | undefined,
        orchestration: string(data, 'orchestration') as Api['InterviewOrchestrationEnum'],
        resume_id: string(data, 'resume') || null, job_description_id: string(data, 'job') || null,
        allow_external_ai: data.has('external'),
      }
      const session = await request<Api['SessionOutput']>(interviews, { method: 'POST', payload })
      void cache.invalidateQueries({ queryKey: [interviews] })
      navigate(`/interviews/${session.id}/${string(data, 'modality')}`)
    }))}>
      <div className="form-grid">
        <Field label="Job role"><input name="role" required maxLength={120} defaultValue={profile?.target_job_role.slice(0, 120)} placeholder="Backend engineer" /></Field>
        <Field label="Interview type"><select name="type" defaultValue={profile?.interview_preferences.categories?.[0] ?? 'technical'}><SelectOptions values={interviewTypes} /></select></Field>
        <Field label="Difficulty"><select name="difficulty" defaultValue={profile?.experience_level || 'beginner'}><SelectOptions values={difficulties} /></select></Field>
        <Field label="Knowledge topic"><select name="topic"><option value="">Automatically select</option><SelectOptions values={knowledgeTopics} /></select></Field>
        <Field label="Minutes"><input type="number" name="duration" required min={1} max={60} defaultValue={profile?.interview_preferences.duration_minutes ?? 20} /></Field>
        <Field label="Number of questions"><input type="number" name="count" required min={1} max={20} defaultValue={profile?.interview_preferences.question_count ?? 5} /></Field>
        <Field label="Answer mode"><select name="modality" defaultValue={profile?.interview_preferences.modality ?? 'text'}><SelectOptions values={['text', 'voice']} /></select></Field>
        <Field label="Orchestration"><select name="orchestration"><option value="deterministic">Standard interview</option><option value="langgraph">Adaptive topic planning</option></select></Field>
      </div>
      <DocumentFields approvedOnly />
      <Check name="external">Allow the configured AI provider to process interview context and submitted answers.</Check>
      <ErrorState error={action.error} /><Submit pending={action.pending}>Create interview</Submit>
    </form></Card></>
}

export function InterviewHistory() {
  const [page, setPage] = useState('')
  const list = usePage<Api['SessionListOutput']>(interviews, page)
  return <><PageHeader title="Interview history" description="Continue an interview or review feedback from past practice." action={<Link className="primary" to="/interviews/new">New interview</Link>} />
    <Card>{list.isPending && <Loading />}{list.error && <ErrorState error={list.error} retry={() => void list.refetch()} />}
      {list.data && <>{list.data.results.length ? <ul className="item-list">{list.data.results.map(item => <li key={item.id}><div><strong>{item.configuration.job_role}</strong><small>{humanize(item.configuration.interview_type)} · {humanize(item.configuration.difficulty)} · {dateLabel(item.created_at)}</small></div>
        <div className="actions"><Status value={item.status} />
          {isFinished(item.status) ? <Link to={`/interviews/${item.id}/feedback`}>View feedback</Link> : <><Link to={`/interviews/${item.id}/text`}>Text room</Link><Link to={`/interviews/${item.id}/voice`}>Voice room</Link></>}</div></li>)}</ul> :
        <Empty title="No practice sessions yet"><Link to="/interviews/new">Create your first interview</Link></Empty>}<Pagination data={list.data} setPage={setPage} /></>}
    </Card></>
}

function useSession(id: string) {
  return useQuery({
    queryKey: [interview(id)], queryFn: ({ signal }) => request<Api['SessionOutput']>(interview(id), { signal }),
    refetchInterval: state => state.state.data?.status === 'in_progress' ? (state.state.data.processing ? 1500 : 5000) : false,
  })
}

type TurnProps = { owner: string; id: string; question: Api['QuestionOutput']; onSaved: () => void }

export function TextTurn({ owner, id, question, onSaved }: TurnProps) {
  const key = answerDraftKey(owner, id, question.id)
  const [draft, setDraft] = useState(() => readDraft(key))
  const [sent, setSent] = useState(false)
  const action = useAction()
  return <form className="form" onSubmit={event => form(event, () => void action.run(async () => {
    const text = draft.trim()
    await request<Api['AnswerOutput']>(endpoint('/api/v1/interviews/{id}/questions/{question_id}/answers/', { id, question_id: question.id }), {
      method: 'POST', payload: { text },
    })
    writeDraft(key, '')
    setSent(true)
    onSaved()
  }))}>
    <Field label="Your answer" hint="Drafts stay in this browser tab until submitted or you sign out."><textarea rows={7} maxLength={8000} required value={draft} disabled={action.pending || sent}
      onChange={event => { setDraft(event.target.value); writeDraft(key, event.target.value) }} /></Field>
    <ErrorState error={action.error} />
    {action.error instanceof TypeError && <Notice>Your draft is still available. Submit the same answer to retry safely.</Notice>}
    {sent ? <Notice>Answer saved. Waiting for the next step.</Notice> : <Submit pending={action.pending} disabled={!draft.trim()}>Submit answer</Submit>}
  </form>
}

const transitions = {
  start: '/api/v1/interviews/{id}/start/', pause: '/api/v1/interviews/{id}/pause/',
  resume: '/api/v1/interviews/{id}/resume/', cancel: '/api/v1/interviews/{id}/cancel/',
} as const

export function InterviewRoom({ voice = false }: { voice?: boolean }) {
  const { id = '' } = useParams()
  const { user } = useAuth()
  const session = useSession(id)
  const cache = useQueryClient()
  const action = useAction()
  const [confirmCancel, setConfirmCancel] = useState(false)
  const [previousPosition, setPreviousPosition] = useState(0)
  const [questionId, setQuestionId] = useState('')
  const item = session.data
  const question = item?.current_question
  const position = question?.position ?? previousPosition
  const mode = voice ? 'Voice' : 'Text'
  useEffect(() => {
    if (question?.id) document.getElementById('current-question')?.focus()
  }, [question?.id])
  function saved() {
    if (question) {
      setPreviousPosition(question.position)
      setQuestionId(question.id)
    }
    void session.refetch()
  }
  function transition(name: keyof typeof transitions) {
    return action.run(async () => {
      const result = await request<Api['SessionOutput']>(endpoint(transitions[name], { id }), { method: 'POST', payload: {} })
      if (question) setPreviousPosition(question.position)
      await cache.cancelQueries({ queryKey: [interview(id)] })
      cache.setQueryData([interview(id)], result)
      void cache.invalidateQueries({ queryKey: [interviews] })
      setConfirmCancel(false)
    })
  }
  return <><PageHeader title={`${mode} interview room`} description={item?.configuration.job_role}
    action={<Link className="secondary" to={`/interviews/${id}/${voice ? 'text' : 'voice'}`}>{voice ? 'Switch to text room' : 'Switch to voice room'}</Link>} />
    {session.isPending && <Loading />}{session.error && <ErrorState error={session.error} retry={() => void session.refetch()} />}
    {item && <><Card><div className="room-meta"><Status value={item.status} /><span>{humanize(item.configuration.interview_type)} · {humanize(item.configuration.difficulty)}</span>
      {!isFinished(item.status) && <span>Time remaining <strong>{Math.floor(item.remaining_seconds / 60)}:{String(item.remaining_seconds % 60).padStart(2, '0')}</strong></span>}</div>
      {!isFinished(item.status) && <Progress label={position ? `Question ${position} of ${item.configuration.question_count}` : `Up to ${item.configuration.question_count} questions`} value={position} max={item.configuration.question_count} />}
      <div className="actions">
        {item.status === 'created' && <button className="primary" disabled={action.pending} onClick={() => void transition('start')}>Start interview</button>}
        {item.status === 'in_progress' && <button className="secondary" disabled={action.pending} onClick={() => void transition('pause')}>Pause interview</button>}
        {item.status === 'paused' && <button className="primary" disabled={action.pending} onClick={() => void transition('resume')}>Resume interview</button>}
        {isFinished(item.status) ? <Link className="primary" to={`/interviews/${id}/feedback`}>View feedback</Link> :
          confirmCancel ? <><button className="danger" disabled={action.pending} onClick={() => void transition('cancel')}>Confirm end interview</button><button className="secondary" onClick={() => setConfirmCancel(false)}>Keep practicing</button></> :
            <button className="secondary" disabled={action.pending} onClick={() => setConfirmCancel(true)}>End interview</button>}
      </div><ErrorState error={action.error} />
      {item.last_provider_error && <Notice>AI processing encountered a problem. Saved answers remain available in the interview history.</Notice>}
    </Card>
    {item.processing && <Card><Loading label="Preparing the next interview step" /><p>Preparing the next interview step…</p></Card>}
    {item.status === 'paused' && <Notice>This interview is paused. Resume when you’re ready.</Notice>}
    {question && user && <Card>
      <h2 id="current-question" tabIndex={-1}>{question.prompt}</h2>
      {question.follow_up_to && <p className="muted">Follow-up question</p>}
      {question.id === questionId ? <Notice>Answer saved. Preparing the next step.</Notice> :
        <div className="stack" key={question.id}>
          {voice && <VoiceTurn owner={user.id} id={id} question={question} onSaved={saved} language={user.profile.preferred_interview_language} />}
          <TextTurn owner={user.id} id={id} question={question} onSaved={saved} />
        </div>}
    </Card>}</>}
  </>
}

function Recurring({ title, items }: { title: string; items: Api['RecurringItem'][] }) {
  return <Card title={title}>{items.length ? <ul className="item-list">{items.map(item => <li key={`${item.kind}:${item.label}`}><span>{item.label}</span><small>{item.answer_count} answers</small></li>)}</ul> : <p className="muted">No recurring findings recorded.</p>}</Card>
}

function AnswerFeedback({ feedback }: { feedback: Api['FeedbackOutput'] }) {
  const result = feedback.result
  return <div className="stack">
    <div className="actions"><Status value={feedback.status} /><span>{feedback.aggregate_score === null ? 'No aggregate score' : `${feedback.aggregate_score}/100`}</span><small>{feedback.rubric_key} · rubric {feedback.rubric_version}</small></div>
    {result && <>
      <ul className="finding-list">{result.dimensions.map(dimension => <li key={dimension.key}><strong>{dimension.label}</strong><small>{dimension.score === null ? 'Unscored' : `Rating ${dimension.score}/${feedback.rubric_anchors.length - 1}${feedback.rubric_anchors[dimension.score] ? ` (${feedback.rubric_anchors[dimension.score]})` : ''}`} · Weight {dimension.weight}</small>
        {dimension.answer_evidence && <blockquote>{dimension.answer_evidence.text}</blockquote>}</li>)}</ul>
      {([['Correctly explained concepts', result.correct_concepts], ['Missing or incorrect concepts', result.missing_or_incorrect_concepts]] as const).map(([title, list]) =>
        list.length > 0 && <section key={title}><h3>{title}</h3><ul className="finding-list">{list.map((concept, index) => <li key={index}><strong>{concept.concept}</strong>
          {concept.answer_evidence && <blockquote>{concept.answer_evidence.text}</blockquote>}{concept.citation && <ul><Citation source={concept.citation} /></ul>}</li>)}</ul></section>)}
      {([['Suggestions', result.suggestions], ['Follow-up questions', result.follow_up_questions], ['Evaluation limitations', result.limitations]] as const).map(([title, list]) =>
        list.length > 0 && <section key={title}><h3>{title}</h3><ul className="plain-list">{list.map((text, index) => <li key={index}>{text}</li>)}</ul></section>)}
      {result.example_answer && <div><h3>Example answer</h3><p>{result.example_answer.template}</p>{result.example_answer.citation && <ul><Citation source={result.example_answer.citation} /></ul>}</div>}
      {(result.citations.length > 0 || result.learning_resources.length > 0) && <div><h3>Sources and learning resources</h3><ul>{[...new Map([...result.citations, ...result.learning_resources].map(source => [source.chunk_id, source])).values()].map(source => <Citation key={source.chunk_id} source={source} />)}</ul></div>}
    </>}
    {feedback.retrieved_sources.length > 0 && <details><summary>Retrieved references</summary><ul>{feedback.retrieved_sources.map(source => <Citation key={source.chunk_id} source={source} />)}</ul></details>}
  </div>
}

export function FeedbackPage() {
  const { id = '' } = useParams()
  const session = useSession(id)
  const { user } = useAuth()
  const finished = isFinished(session.data?.status)
  const historyUrl = endpoint('/api/v1/interviews/{id}/history/', { id })
  const summaryUrl = endpoint('/api/v1/interviews/{id}/feedback/', { id })
  const history = useQuery({ queryKey: [historyUrl], enabled: finished, queryFn: ({ signal }) => request<Api['HistoryItem'][]>(historyUrl, { signal }) })
  const summary = useQuery({ queryKey: [summaryUrl], enabled: finished, queryFn: ({ signal }) => request<Api['SessionFeedbackOutput']>(summaryUrl, { signal }) })
  const answers = (history.data ?? []).filter(entry => entry.answer)
  const details = useQueries({ queries: answers.map(entry => {
    const path = endpoint('/api/v1/interviews/{id}/questions/{question_id}/feedback/', { id, question_id: entry.question.id })
    return { queryKey: [path], queryFn: async ({ signal }: { signal: AbortSignal }) => {
      try { return await request<Api['FeedbackOutput']>(path, { signal }) }
      catch (error) { if (error instanceof ApiError && error.status === 404) return null; throw error }
    } }
  }) })
  useEffect(() => {
    if (user && history.data) for (const entry of history.data) {
      if (entry.answer) writeDraft(answerDraftKey(user.id, id, entry.question.id), '')
    }
  }, [history.data, id, user])
  return <><PageHeader title="Interview feedback" description={session.data?.configuration.job_role} action={<Link className="secondary" to="/interviews">Interview history</Link>} />
    {session.isPending && <Loading />}{session.error && <ErrorState error={session.error} retry={() => void session.refetch()} />}
    {session.data && !finished && <Card><Empty title="Feedback becomes available when the interview ends"><Link to={`/interviews/${id}/text`}>Return to interview</Link></Empty></Card>}
    {finished && <>
      {summary.isPending && <Loading />}{summary.error && <ErrorState error={summary.error} retry={() => void summary.refetch()} />}
      {summary.data && <><div className="metric-grid">
        <Card title="Average score"><strong className="metric">{summary.data.average_score === null ? '—' : `${summary.data.average_score}/100`}</strong><small>{summary.data.scored_answers} scored answers · rubric {summary.data.rubric_version || 'unavailable'}</small></Card>
        <Card title="Evaluated answers"><strong className="metric">{summary.data.evaluated_answers}/{summary.data.total_answers}</strong><small>Feedback is for interview practice.</small></Card>
      </div><div className="split"><Recurring title="Recurring knowledge gaps" items={summary.data.repeated_knowledge_gaps} /><Recurring title="Recurring strengths" items={summary.data.repeated_strengths} /></div>
        {summary.data.limitations.length > 0 && <Notice>{summary.data.limitations.join(' ')}</Notice>}</>}
      {history.isPending && <Loading />}{history.error && <ErrorState error={history.error} retry={() => void history.refetch()} />}
      {history.data && !history.data.length && <Card><Empty title="No questions were saved" /></Card>}
      {history.data?.map(entry => {
        const detail = details[answers.indexOf(entry)]
        return <Card key={entry.question.id} title={`Question ${entry.question.position}`}>
          <p><strong>{entry.question.prompt}</strong></p>{entry.answer ? <blockquote>{entry.answer.text}</blockquote> : <p className="muted">No answer submitted.</p>}
          {entry.question_sources.length > 0 && <details><summary>Question references</summary><ul>{entry.question_sources.map(source => <Citation key={source.chunk_id} source={source} />)}</ul></details>}
          {entry.assessment?.feedback && !detail?.data?.result && <p>{entry.assessment.feedback}</p>}
          {detail?.isPending && <Loading />}{detail?.error && <ErrorState error={detail.error} retry={() => void detail.refetch()} />}
          {detail?.data ? <AnswerFeedback feedback={detail.data} /> : detail?.data === null && <p className="muted">Detailed rubric feedback is unavailable.</p>}
        </Card>
      })}
      <Link className="primary" to="/learning">Open learning roadmap</Link>
    </>}
  </>
}
