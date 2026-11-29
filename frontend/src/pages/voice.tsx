import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Mic, Pause, Play, Square, Volume2 } from 'lucide-react'
import { ApiError, endpoint, isProcessing, request, safeExternal } from '../api/client'
import type { Api } from '../api/client'
import { answerDraftKey, readDraft, writeDraft } from '../drafts'
import { useRecorder } from '../recorder'
import { Check, ErrorState, Field, Loading, Notice, Status, Submit, form, humanize, useAction } from '../ui'

type VoiceProps = { owner: string; id: string; question: Api['QuestionOutput']; onSaved: () => void; language: string }

function AudioPreview({ blob, label, autoplay = false }: { blob: Blob; label: string; autoplay?: boolean }) {
  const [src, setSrc] = useState('')
  useEffect(() => {
    const url = URL.createObjectURL(blob)
    setSrc(url)
    return () => URL.revokeObjectURL(url)
  }, [blob])
  return src && <audio controls autoPlay={autoplay} src={src} aria-label={label} />
}

function Speak({ id, question, policy, language }: VoiceProps & { policy?: Api['VoicePolicyOutput'] }) {
  const browser = 'speechSynthesis' in window && typeof SpeechSynthesisUtterance !== 'undefined'
  const [hosted, setHosted] = useState<Blob | null>(null)
  const [consent, setConsent] = useState(false)
  const action = useAction()
  useEffect(() => () => { if (browser) speechSynthesis.cancel() }, [browser])
  return <div className="stack">
    {browser && <div className="actions"><button className="secondary" onClick={() => void action.run(async () => {
      speechSynthesis.cancel()
      const utterance = new SpeechSynthesisUtterance(question.prompt)
      utterance.lang = language || 'en'
      const matching = speechSynthesis.getVoices().filter(voice => voice.localService && voice.lang.split('-')[0] === utterance.lang.split('-')[0])
      if (!matching.length) throw new Error('No on-device voice is available for your preferred language. Check the device speech settings.')
      utterance.voice = matching.find(voice => voice.lang === utterance.lang) ?? matching[0]
      speechSynthesis.speak(utterance)
    })}><Volume2 size={18} aria-hidden /> Play question</button>
    <button className="secondary" onClick={() => speechSynthesis.cancel()}>Stop playback</button></div>}
    {policy?.hosted_tts_enabled && <form className="form" onSubmit={event => form(event, () => void action.run(async () => {
      setHosted(await request<Blob>(endpoint('/api/v1/interviews/{id}/questions/{question_id}/speech/', { id, question_id: question.id }), {
        method: 'POST', payload: { consent, policy_version: policy.policy_version }, blob: true,
      }))
    }))}><Check checked={consent} onChange={event => setConsent(event.target.checked)}>Send this question to the hosted speech provider.</Check>
      {safeExternal(policy.tts_privacy_url) && <a href={safeExternal(policy.tts_privacy_url)} target="_blank" rel="noopener noreferrer">Hosted speech privacy notice</a>}
      <Submit pending={action.pending} disabled={!consent} className="secondary">Generate question audio</Submit>
      {hosted && <AudioPreview blob={hosted} label="Hosted question audio" />}</form>}
    <ErrorState error={action.error} />
  </div>
}

function Transcript({ recording, voice, onUpdate }: { recording: Api['RecordingOutput']; voice: VoiceProps; onUpdate: (entry: Api['RecordingOutput']) => void }) {
  const { owner, id, question, onSaved } = voice
  const key = answerDraftKey(owner, id, question.id) + ':transcript'
  const [text, setText] = useState(() => readDraft(key) || recording.transcript || '')
  const action = useAction()
  const path = endpoint('/api/v1/interviews/{id}/questions/{question_id}/voice/{recording_id}/', { id, question_id: question.id, recording_id: recording.id })
  return <form className="form" onSubmit={event => form(event, () => void action.run(async () => {
    const current = text.trim() === recording.transcript ? recording : await request<Api['RecordingOutput']>(path, {
      method: 'PATCH', payload: { text: text.trim(), revision: recording.revision },
    })
    onUpdate(current)
    await request<Api['AnswerOutput']>(endpoint('/api/v1/interviews/{id}/questions/{question_id}/voice/{recording_id}/confirm/', { id, question_id: question.id, recording_id: current.id }), {
      method: 'POST', payload: { revision: current.revision },
    })
    writeDraft(key, '')
    writeDraft(answerDraftKey(owner, id, question.id), '')
    onSaved()
  }))}>
    <Field label="Review transcript" hint="Correct the text before submitting it for evaluation."><textarea value={text} rows={6} required maxLength={8000}
      disabled={action.pending} onChange={event => { setText(event.target.value); writeDraft(key, event.target.value) }} /></Field>
    <ErrorState error={action.error} />
    <Submit pending={action.pending} disabled={!text.trim()}>Confirm transcript and submit</Submit>
  </form>
}

export function VoiceTurn(props: VoiceProps) {
  const { id, question, language } = props
  const cache = useQueryClient()
  const [consentVersion, setConsentVersion] = useState('')
  const [customLanguage, setCustomLanguage] = useState<string | undefined>()
  const action = useAction()
  const policy = useQuery({
    queryKey: ['voice-policy'], queryFn: ({ signal }) => request<Api['VoicePolicyOutput']>(endpoint('/api/v1/voice/options/'), { signal }),
  })
  const opts = policy.data
  const recordingPath = endpoint('/api/v1/interviews/{id}/questions/{question_id}/voice/', { id, question_id: question.id })
  const recording = useQuery({
    queryKey: [recordingPath],
    queryFn: async ({ signal }) => {
      try { return await request<Api['RecordingOutput']>(recordingPath, { signal }) }
      catch (error) { if (error instanceof ApiError && error.status === 404) return null; throw error }
    },
    refetchInterval: query => isProcessing(query.state.data?.status) ? 2200 : false,
  })
  const saved = recording.data
  const initialLanguage = customLanguage ?? (opts?.default_language || language.split('-')[0])
  const checked = Boolean(opts && consentVersion === opts.policy_version)
  const recorder = useRecorder(opts?.max_audio_seconds ?? 10, opts?.max_audio_bytes ?? 0, checked)
  const audioDraft = recorder.draft
  const canRecord = Boolean(opts?.transcription_enabled && recorder.format && !saved && !recording.isPending && !recording.error)
  const link = safeExternal(opts?.stt_privacy_url)
  const languageValid = !initialLanguage || /^[a-z]{2,3}$/.test(initialLanguage)
  function update(entry: Api['RecordingOutput'] | null) { cache.setQueryData([recordingPath], entry) }

  return <section className="recording-panel" aria-label="Voice answer">
    <Speak {...props} policy={opts} />
    <h3>Record your answer</h3>
    <ErrorState error={policy.error} retry={() => void policy.refetch()} />
    <ErrorState error={recording.error} retry={() => void recording.refetch()} />
    <ErrorState error={recorder.error} /><ErrorState error={action.error} />
    {(policy.isPending || recording.isPending) && <Loading label="Checking voice options" />}
    {opts && !opts.transcription_enabled && <Notice>Transcription is unavailable. You can type your answer below.</Notice>}
    {opts?.transcription_enabled && !recorder.format && <Notice>This browser cannot record a supported audio format. You can type your answer below.</Notice>}
    {canRecord && opts && <>
      <p>Audio is sent to {opts.provider_label || 'the configured transcription provider'}{opts.provider_host && ` (${opts.provider_host})`}. The platform keeps audio for up to {opts.audio_retention_hours} hours and unconfirmed transcripts for up to {opts.draft_retention_hours} hours. {link && <a href={link} target="_blank" rel="noopener noreferrer">Provider privacy notice</a>}</p>
      <Check checked={checked} disabled={recorder.stage !== 'idle'} onChange={event => setConsentVersion(event.target.checked ? opts.policy_version : '')}>I consent to microphone recording and audio processing for this answer.</Check>
      <Field label="Transcription language" hint="Use a two- or three-letter code, or leave blank for automatic detection."><input maxLength={3} value={initialLanguage} disabled={recorder.stage !== 'idle' || Boolean(audioDraft)} onChange={event => setCustomLanguage(event.target.value.toLowerCase())} /></Field>
      <div className="actions">
        {!audioDraft && recorder.stage === 'idle' && <button className="secondary" disabled={!checked || !languageValid} onClick={() => void recorder.start(initialLanguage)}><Mic size={18} aria-hidden /> Start recording</button>}
        {(recorder.stage === 'recording' || recorder.stage === 'paused') && <>
          <button className="secondary" onClick={recorder.togglePause}>{recorder.stage === 'paused' ? <><Play size={18} aria-hidden /> Resume recording</> : <><Pause size={18} aria-hidden /> Pause recording</>}</button>
          <button className="secondary" onClick={recorder.stop}><Square size={18} aria-hidden /> Stop recording</button>
        </>}
        <span role="timer" aria-label="Recording time">{recorder.elapsed}s / {opts.max_audio_seconds}s</span>
      </div>
      {recorder.stage === 'requesting' && <Notice>Waiting for microphone permission…</Notice>}
      {audioDraft && <>
        <AudioPreview blob={audioDraft.audio} label="Recording preview" />
        <div className="actions"><button className="primary" disabled={action.pending || !checked} onClick={() => void action.run(async () => {
          const payload = new FormData()
          const type = audioDraft.audio.type.split(';')[0].split('/')[1]
          payload.set('audio', audioDraft.audio, `recording.${type === 'mp4' ? 'm4a' : type}`)
          payload.set('upload_id', audioDraft.uploadId)
          payload.set('language', audioDraft.language)
          payload.set('policy_version', opts.policy_version)
          payload.set('consent', 'true')
          try { update(await request<Api['RecordingOutput']>(recordingPath, { method: 'POST', payload })) }
          catch (error) {
            if (error instanceof ApiError && error.code === 'VOICE_CONSENT_REQUIRED') void policy.refetch()
            throw error
          }
          recorder.clear()
        })}>{action.pending ? 'Uploading…' : 'Transcribe recording'}</button>
        <button className="secondary" disabled={action.pending} onClick={recorder.clear}>Record again</button></div>
      </>}
    </>}
    {saved && <>
      <div className="actions"><Status value={saved.status} />{saved.error_code && humanize(saved.error_code.toLowerCase())}</div>
      {isProcessing(saved.status) && <Notice>Transcribing your recording. This page updates automatically.</Notice>}
      {saved.audio_url?.startsWith('/api/v1/') && <audio controls aria-label="Uploaded recording" src={saved.audio_url} />}
      {saved.status === 'review' && <Transcript recording={saved} voice={props} onUpdate={update} key={saved.id} />}
      {saved.status === 'confirmed' && <Notice>This recording was submitted as an answer.</Notice>}
      {saved.speech_metrics && <p className="muted">Speech metrics · {saved.speech_metrics.duration_seconds}s · {saved.speech_metrics.approximate_words_per_minute} words/min · {saved.speech_metrics.filler_words_per_100} fillers per 100 words</p>}
      {saved.status !== 'confirmed' && <button className="secondary" disabled={action.pending} onClick={() => void action.run(async () => {
        await request<void>(endpoint('/api/v1/interviews/{id}/questions/{question_id}/voice/{recording_id}/', { id, question_id: question.id, recording_id: saved.id }), { method: 'DELETE' })
        writeDraft(answerDraftKey(props.owner, id, question.id) + ':transcript', '')
        update(null)
      })}>Discard recording</button>}
    </>}
  </section>
}
