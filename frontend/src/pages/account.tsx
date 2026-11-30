import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { ApiError, endpoint, me, request } from '../api/client'
import type { Api } from '../api/client'
import { accountKey, useAuth } from '../auth'
import { Card, Check, ErrorState, Field, Notice, PageHeader, SelectOptions, Submit, form, password, string, useAction } from '../ui'
import { difficulties } from '../constants'

type Mode = 'login' | 'register' | 'verify-email' | 'forgot-password' | 'reset-password' | 'resend-verification'
const titles: Record<Mode, string> = {
  login: 'Sign in', register: 'Create your account', 'verify-email': 'Verify your email',
  'forgot-password': 'Request a password reset', 'reset-password': 'Choose a new password', 'resend-verification': 'Resend verification email',
}

export function AuthPage({ mode }: { mode: Mode }) {
  const auth = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const action = useAction()
  const submitError = mode === 'login' && action.error instanceof ApiError && action.error.code === 'INVALID_CREDENTIALS'
    ? new Error('Could not sign in. Check your email and password. If you still need to verify your email, use the resend link below.')
    : action.error
  const [message, setMessage] = useState('')
  const usesToken = mode === 'verify-email' || mode === 'reset-password'
  const [token, setToken] = useState(() => usesToken ? new URLSearchParams(window.location.hash.slice(1)).get('token') ?? '' : '')
  const policy = useQuery({
    queryKey: ['registration-policy'], enabled: mode === 'register',
    queryFn: ({ signal }) => request<Api['CSRF']>(endpoint('/api/v1/auth/csrf/'), { signal, public: true }),
    select: data => data.policy_version,
  })

  useEffect(() => {
    if (usesToken && window.location.hash) window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
  }, [usesToken])

  async function submit(data: FormData) {
    switch (mode) {
      case 'login': {
        const user = await auth.signIn({ email: string(data, 'email'), password: password(data) })
        const from = (location.state as { from?: string } | null)?.from
        navigate(from && from.startsWith('/') && !from.startsWith('//') ? from : user.profile.target_job_role ? '/dashboard' : '/onboarding', { replace: true })
        break
      }
      case 'register': {
        const payload: Api['Register'] = { email: string(data, 'email'), password: password(data), display_name: string(data, 'name'), accepted_policy_version: policy.data ?? '' }
        const result = await request<Api['Message']>(endpoint('/api/v1/auth/register/'), { method: 'POST', payload, public: true })
        setMessage(result.message)
        break
      }
      case 'verify-email':
        await request<Api['VerifyOutput']>(endpoint('/api/v1/auth/verify-email/'), { method: 'POST', payload: { token }, public: true })
        setToken('')
        setMessage('Email verified. You can now sign in.')
        break
      case 'reset-password':
        await request<void>(endpoint('/api/v1/auth/password-reset/confirm/'), { method: 'POST', payload: { token, new_password: password(data) }, public: true })
        auth.clearSession()
        setToken('')
        setMessage('Password updated. Sign in with your new password.')
        break
      default: {
        const path = mode === 'forgot-password' ? endpoint('/api/v1/auth/password-reset/') : endpoint('/api/v1/auth/resend-verification/')
        const result = await request<Api['Message']>(path, { method: 'POST', payload: { email: string(data, 'email') }, public: true })
        setMessage(result.message)
      }
    }
  }

  return <div className="auth-panel"><Card><PageHeader title={titles[mode]} description={mode === 'register' ? 'Set up your interview preparation workspace.' : undefined} />
    {mode === 'login' && auth.expired && <Notice>Your session expired. Sign in to continue.</Notice>}
    {message ? <><Notice>{message}</Notice><Link className="secondary" to="/login">Back to sign in</Link></> : <form className="form" onSubmit={event => form(event, data => void action.run(() => submit(data)))}>
      {mode === 'register' && <Field label="Display name"><input name="name" autoComplete="name" maxLength={100} required /></Field>}
      {!usesToken && <Field label="Email"><input name="email" type="email" autoComplete="email" required /></Field>}
      {usesToken && <Field label="Token from your email"><input value={token} required autoComplete="off" onChange={event => setToken(event.target.value.trim())} /></Field>}
      {['login', 'register', 'reset-password'].includes(mode) && <Field label={mode === 'reset-password' ? 'New password' : 'Password'} hint={mode !== 'login' ? 'Use at least 12 characters.' : undefined}><input name="password" type="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} minLength={mode === 'login' ? undefined : 12} required /></Field>}
      {mode === 'register' && <><ErrorState error={policy.error} retry={() => void policy.refetch()} /><Check name="policy" required disabled={!policy.data}>I accept the platform policy, version {policy.data ?? 'loading'}.</Check></>}
      <ErrorState error={submitError} /><Submit pending={action.pending} disabled={mode === 'register' && !policy.data}>{titles[mode]}</Submit>
    </form>}
    <div className="auth-links">{mode !== 'login' && !message && <Link to="/login">Back to sign in</Link>}
      {mode === 'login' && <><Link to="/register">Create an account</Link><Link to="/forgot-password">Forgot password?</Link></>}
      {['login', 'register', 'verify-email'].includes(mode) && <Link to="/resend-verification">Resend verification email</Link>}</div>
  </Card></div>
}

const profileCategories = ['technical', 'behavioral', 'hr', 'system_design'] as const

export function ProfilePage({ onboarding = false }: { onboarding?: boolean }) {
  const { user } = useAuth()
  return user ? <ProfileForm key={user.profile.version} user={user} onboarding={onboarding} /> : null
}

function ProfileForm({ user, onboarding }: { user: Api['Account']; onboarding: boolean }) {
  const cache = useQueryClient()
  const action = useAction()
  const navigate = useNavigate()
  const [saved, setSaved] = useState(false)
  const profile = user.profile
  const prefs = profile.interview_preferences

  async function save(data: FormData) {
    const list = (key: string) => string(data, key).split('\n').map(value => value.trim()).filter(Boolean)
    const payload: Api['PatchedProfileInput'] = {
      display_name: string(data, 'name'), target_job_role: string(data, 'role'),
      timezone: string(data, 'timezone'), experience_level: (string(data, 'level') || undefined) as Api['ProfileInputExperienceLevelEnum'] | undefined,
      technical_skills: list('skills'), preparation_goals: list('goals'), preferred_interview_language: string(data, 'language'),
      interview_preferences: {
        categories: data.getAll('category') as Api['CategoriesEnum'][],
        modality: string(data, 'modality') as Api['ModalityEnum'],
        question_count: Number(data.get('count')), duration_minutes: Number(data.get('duration')),
      },
    }
    const next = await request<Api['Account']>(me, { method: 'PATCH', payload, headers: { 'If-Match': `"${profile.version}"` } })
    cache.setQueryData(accountKey, next)
    if (onboarding) navigate('/dashboard')
    else setSaved(true)
  }

  return <>
    {onboarding && <PageHeader title="Set up your profile" description="Your preferences help configure future practice sessions." />}
    <Card title={onboarding ? undefined : 'Profile'}>
      <form className="form" onSubmit={event => form(event, data => void action.run(() => save(data)))}>
        <div className="form-grid">
          <Field label="Display name"><input name="name" defaultValue={profile.display_name} maxLength={100} required /></Field>
          <Field label="Target job role"><input name="role" defaultValue={profile.target_job_role} maxLength={200} required={onboarding} /></Field>
          <Field label="Experience level"><select name="level" defaultValue={profile.experience_level}><option value="">Select a level</option><SelectOptions values={difficulties} /></select></Field>
          <Field label="Timezone" hint="Enter an IANA timezone, such as Asia/Kolkata."><input name="timezone" defaultValue={profile.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone} required /></Field>
          <Field label="Preferred interview language" hint="Use a language tag such as en or en-IN."><input name="language" defaultValue={profile.preferred_interview_language || 'en'} maxLength={16} required /></Field>
          <Field label="Preferred interview room"><select name="modality" defaultValue={prefs.modality ?? 'text'}><SelectOptions values={['text', 'voice']} /></select></Field>
          <Field label="Questions per session"><input type="number" name="count" min={5} max={20} defaultValue={prefs.question_count ?? 5} required /></Field>
          <Field label="Session minutes"><input type="number" name="duration" min={10} max={60} defaultValue={prefs.duration_minutes ?? 30} required /></Field>
        </div>
        <fieldset><legend>Preferred interview categories</legend><div className="actions">{profileCategories.map(category => <Check key={category} name="category" value={category} defaultChecked={prefs.categories?.includes(category)}>{category.replace('_', ' ')}</Check>)}</div></fieldset>
        <Field label="Technical skills" hint="One skill per line."><textarea name="skills" rows={3} defaultValue={profile.technical_skills.join('\n')} /></Field>
        <Field label="Preparation goals" hint="One goal per line."><textarea name="goals" rows={3} defaultValue={profile.preparation_goals.join('\n')} /></Field>
        <ErrorState error={action.error} />
        {saved && <Notice>Profile saved.</Notice>}
        <div className="actions"><Submit pending={action.pending}>Save profile</Submit>{onboarding && <Link to="/dashboard">Skip for now</Link>}</div>
      </form>
    </Card>
  </>
}
