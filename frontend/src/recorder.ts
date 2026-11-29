import { useCallback, useEffect, useRef, useState } from 'react'

const formats = ['audio/webm;codecs=opus', 'audio/mp4;codecs=mp4a.40.2', 'audio/mp4', 'audio/ogg;codecs=opus'] as const
export function recordingFormat() {
  return typeof MediaRecorder !== 'undefined' && typeof navigator.mediaDevices?.getUserMedia === 'function'
    ? formats.find(format => MediaRecorder.isTypeSupported(format)) : undefined
}

export type AudioDraft = { audio: Blob; uploadId: string; language: string }
type Stage = 'idle' | 'requesting' | 'recording' | 'paused' | 'stopping'

export function useRecorder(maxSeconds: number, maxBytes: number, consent: boolean) {
  const [stage, setStage] = useState<Stage>('idle')
  const [draft, setDraft] = useState<AudioDraft | null>(null)
  const [elapsed, setElapsed] = useState(0)
  const [error, setError] = useState<Error | null>(null)
  const active = useRef<MediaRecorder | null>(null)
  const stream = useRef<MediaStream | null>(null)
  const counter = useRef({ accrued: 0, since: 0 })
  const enabled = useRef(false)
  const generation = useRef(0)
  const format = recordingFormat()

  const release = useCallback(() => {
    stream.current?.getTracks().forEach(track => track.stop())
    stream.current = null
  }, [])

  const stop = useCallback(() => {
    if (!active.current || active.current.state === 'inactive') return
    if (active.current.state === 'recording') counter.current.accrued += performance.now() - counter.current.since
    setElapsed(Math.floor(counter.current.accrued / 1000))
    setStage('stopping')
    active.current.stop()
  }, [])

  useEffect(() => {
    enabled.current = true
    return () => {
      enabled.current = false
      generation.current += 1
      if (active.current && active.current.state !== 'inactive') active.current.stop()
      active.current = null
      release()
    }
  }, [release])

  useEffect(() => {
    if (consent) return
    stop()
  }, [consent, stop])

  useEffect(() => {
    if (stage !== 'recording') return
    const id = setInterval(() => {
      const total = Math.floor((counter.current.accrued + performance.now() - counter.current.since) / 1000)
      setElapsed(total)
      if (total >= maxSeconds) stop()
    }, 100)
    return () => clearInterval(id)
  }, [stage, maxSeconds, stop])

  async function start(language: string) {
    if (!consent || !format || stage !== 'idle') return
    const attempt = ++generation.current
    setStage('requesting')
    setError(null)
    setElapsed(0)
    try {
      const input = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (!enabled.current || generation.current !== attempt) {
        input.getTracks().forEach(track => track.stop())
        return
      }
      stream.current = input
      const recorder = new MediaRecorder(input, { mimeType: format })
      const portions: Blob[] = []
      let size = 0
      active.current = recorder
      recorder.ondataavailable = event => {
        if (!event.data.size) return
        portions.push(event.data)
        size += event.data.size
        if (size > maxBytes) stop()
      }
      recorder.onerror = () => {
        if (active.current !== recorder) return
        release()
        active.current = null
        setStage('idle')
        setError(new Error('Recording failed. Try again or type your answer.'))
      }
      recorder.onstop = () => {
        if (!enabled.current || generation.current !== attempt || active.current !== recorder) return
        release()
        active.current = null
        setStage('idle')
        const audio = new Blob(portions, { type: recorder.mimeType || format })
        if (audio.size && audio.size <= maxBytes) {
          setDraft({ audio, uploadId: crypto.randomUUID(), language })
        } else {
          setError(new Error(audio.size ? 'The recording exceeds the upload limit. Record a shorter answer.' : 'The recording was empty. Try again or type your answer.'))
        }
      }
      counter.current = { accrued: 0, since: performance.now() }
      recorder.start(250)
      setStage('recording')
    } catch (problem) {
      if (!enabled.current || generation.current !== attempt) return
      release()
      active.current = null
      setStage('idle')
      setError(new Error(problem instanceof DOMException && problem.name === 'NotAllowedError'
        ? 'Microphone permission was denied. Change your browser permissions or type your answer.'
        : 'Could not access the microphone. Check your recording device or type your answer.'))
    }
  }

  function togglePause() {
    const recorder = active.current
    if (recorder?.state === 'recording') {
      counter.current.accrued += performance.now() - counter.current.since
      recorder.pause()
      setStage('paused')
    } else if (recorder?.state === 'paused') {
      counter.current.since = performance.now()
      recorder.resume()
      setStage('recording')
    }
  }

  return { stage, draft, elapsed, error, format, start, stop, togglePause, clear: () => setDraft(null) }
}
