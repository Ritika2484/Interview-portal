import { expect, test } from '@playwright/test'
import type { Page, Route } from '@playwright/test'

const candidate = {
  id: 'a4ce7098-8d8c-49d8-a28f-22220f32a91d', role: 'candidate', email: 'candidate@example.invalid', email_verified_at: '2026-11-29T10:00:00Z',
  profile: { display_name: 'Casey', target_job_role: 'Backend engineer', experience_level: 'beginner', technical_skills: ['Django'],
    interview_preferences: { modality: 'text', question_count: 5, duration_minutes: 20 }, preparation_goals: [], preferred_interview_language: 'en', timezone: 'UTC', version: 1 },
}
const id = 'fca861ed-60a5-41b5-8c77-616d34485ffc'
const questionId = '4d6e4e38-ad93-4480-84a2-e31f86a59af2'
const turn = '/api/v1/interviews/' + id + '/questions/' + questionId
const sessionPath = '/api/v1/interviews/' + id + '/'
const csrfPath = '/api/v1/auth/csrf/'
const question = { id: questionId, position: 1, prompt: 'Explain connection pooling.', follow_up_to: null, source: 'local', created_at: '2026-11-29T10:00:00Z' }
const paginated = { next: null, previous: null, results: [] }
const fail = (route: Route, status: number, code: string) => route.fulfill({ status, json: { status, code, detail: code.replaceAll('_', ' ') } })

async function fixtures(page: Page, override: (path: string, route: Route) => Promise<boolean>, initiallyAuthenticated = false, admin = false) {
  let signedIn = initiallyAuthenticated
  let csrf = 'anonymous-csrf'
  const user = admin ? { ...candidate, role: 'administrator' } : candidate
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    const method = route.request().method()
    if (method !== 'GET') expect(route.request().headers()['x-csrftoken']).toBe(csrf)
    if (path === csrfPath) return route.fulfill({ json: { csrf_token: csrf, policy_version: 'test-policy' } })
    if (await override(path, route)) return
    if (path === '/api/v1/auth/login/') {
      signedIn = true
      csrf = 'rotated-csrf'
      return route.fulfill({ json: { user, session_expires_at: '2026-11-29T23:00:00Z' } })
    }
    if (path === '/api/v1/auth/logout/') {
      signedIn = false
      return route.fulfill({ status: 204 })
    }
    if (path === '/api/v1/me/') return signedIn ? route.fulfill({ json: user }) : fail(route, 401, 'NOT_AUTHENTICATED')
    if (['/api/v1/interviews/', '/api/v1/learning/plans/', '/api/v1/resumes/', '/api/v1/job-descriptions/', '/api/v1/gap-analyses/'].includes(path)) return route.fulfill({ json: paginated })
    return fail(route, 404, 'NOT_FOUND')
  })
}

test('mobile sign-in, protected routing, and session expiry', async ({ page }) => {
  let expired = false
  await page.setViewportSize({ width: 390, height: 844 })
  await fixtures(page, async (path, route) => {
    if (expired && path === '/api/v1/me/') { await fail(route, 401, 'NOT_AUTHENTICATED'); return true }
    return false
  })
  await page.goto('/analytics')
  await expect(page).toHaveURL(/\/login$/)
  await page.getByLabel('Email').fill(candidate.email)
  await page.getByLabel('Password', { exact: true }).fill('fixture-password')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Performance analytics' })).toBeVisible()
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page.getByRole('link', { name: 'Overview' }).click()
  await expect(page.getByRole('heading', { name: 'Welcome, Casey' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
  expired = true
  await page.reload()
  await expect(page).toHaveURL(/\/login$/)
})

test('rejected sign-in fits a narrow screen and offers account recovery', async ({ page }) => {
  await page.setViewportSize({ width: 349, height: 757 })
  await page.clock.install()
  let sessionChecks = 0
  await fixtures(page, async (path, route) => {
    if (path === '/api/v1/me/') sessionChecks++
    if (path !== '/api/v1/auth/login/') return false
    await route.fulfill({ status: 401, json: { code: 'INVALID_CREDENTIALS', detail: 'Invalid credentials or account unavailable.' } })
    return true
  })
  await page.goto('/login')
  const email = page.getByLabel('Email')
  await email.fill(candidate.email)
  await page.getByLabel('Password', { exact: true }).fill('fixture-password')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(349)
  const card = await page.locator('.auth-panel .card').boundingBox()
  const field = await email.boundingBox()
  expect(card!.x + card!.width).toBeLessThanOrEqual(333)
  expect(field!.x + field!.width).toBeLessThan(card!.x + card!.width)
  await expect(page.getByRole('alert')).toContainText('verify your email')
  await expect(page.getByRole('link', { name: 'Resend verification email' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Forgot password?' })).toBeVisible()
  const initialChecks = sessionChecks
  await page.clock.fastForward(61_000)
  expect(sessionChecks).toBe(initialChecks)
})

test('resume and job analysis navigate to polled server records', async ({ page }) => {
  const completed = { id, status: 'completed', created_at: '2026-11-29T10:00:00Z', extracted: [], usage: [], error_code: '' }
  let reads = 0
  await fixtures(page, async (path, route) => {
    if (path === '/api/v1/job-descriptions/' && route.request().method() === 'POST') {
      expect(route.request().postDataJSON()).toMatchObject({ allow_external_ai: false })
      await route.fulfill({ status: 202, json: { ...completed, status: 'pending' } }); return true
    }
    if (path === '/api/v1/job-descriptions/' + id + '/') {
      await route.fulfill({ json: { ...completed, status: ++reads === 1 ? 'processing' : 'completed', text: 'Design Django APIs and optimize SQL queries.' } }); return true
    }
    if (path === '/api/v1/resumes/' && route.request().method() === 'POST') {
      expect(route.request().headers()['content-type']).toContain('multipart/form-data; boundary=')
      await route.fulfill({ status: 202, json: { ...completed, status: 'pending' } }); return true
    }
    if (path === '/api/v1/resumes/' + id + '/') {
      await route.fulfill({ json: { ...completed, label: 'My resume', revision: 1, corrections: null, source_text: 'Created Django APIs.' } }); return true
    }
    return false
  }, true)
  await page.goto('/jobs')
  await page.getByLabel('Job description', { exact: true }).fill('Design Django APIs and optimize SQL queries.')
  await page.getByRole('button', { name: 'Analyze job description' }).click()
  await expect(page.getByText('Job analysis is running.')).toBeVisible()
  await expect(page.getByText('Completed', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Resumes', exact: true }).click()
  await page.getByLabel(/Resume file/).setInputFiles({ name: 'fixture.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-test-upload') })
  await page.getByRole('button', { name: 'Upload resume' }).click()
  await expect(page.getByRole('heading', { name: 'Review resume findings' })).toBeVisible()
})

test('text interview survives a lost response and shows saved feedback', async ({ page }) => {
  let status = 'created'
  let attempts = 0
  const answerText = 'Reuse connections instead of reopening them per request.'
  const session = () => ({ id, status, configuration: { job_role: 'Backend engineer', difficulty: 'beginner', interview_type: 'technical', question_count: 1 },
    remaining_seconds: 600, current_question: status === 'in_progress' ? question : null, processing: false })
  await fixtures(page, async (path, route) => {
    if (path === '/api/v1/interviews/' && route.request().method() === 'POST') { await route.fulfill({ status: 201, json: session() }); return true }
    if (path === sessionPath + 'start/') { status = 'in_progress'; await route.fulfill({ json: session() }); return true }
    if (path === sessionPath) { await route.fulfill({ json: session() }); return true }
    if (path === turn + '/answers/') {
      expect(route.request().postDataJSON()).toEqual({ text: answerText })
      if (++attempts === 1) await route.abort('failed')
      else { status = 'completed'; await route.fulfill({ status: 202, json: { id: 'answer', text: answerText } }) }
      return true
    }
    if (path === sessionPath + 'history/') {
      await route.fulfill({ json: [{ question, answer: { text: answerText }, question_sources: [], assessment: null }] }); return true
    }
    if (path === sessionPath + 'feedback/') {
      await route.fulfill({ json: { average_score: null, rubric_version: '', scored_answers: 0, evaluated_answers: 1, total_answers: 1, repeated_knowledge_gaps: [], repeated_strengths: [], limitations: [] } }); return true
    }
    return false
  }, true)
  await page.goto('/interviews/new')
  await page.getByRole('button', { name: 'Create interview' }).click()
  await page.getByRole('button', { name: 'Start interview' }).click()
  await expect(page.getByRole('heading', { name: question.prompt })).toBeFocused()
  await page.getByLabel(/Your answer/).fill(answerText)
  await page.getByRole('button', { name: 'Submit answer' }).click()
  await expect(page.getByText('Your draft is still available.', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: 'Submit answer' }).click()
  await page.getByRole('link', { name: 'View feedback' }).click()
  await expect(page.getByText(answerText)).toBeVisible()
  expect(attempts).toBe(2)
})

test('voice room requires consent before microphone access and offers text on denial', async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: () => Promise.reject(new DOMException('Denied', 'NotAllowedError')) } })
  })
  await fixtures(page, async (path, route) => {
    if (path === sessionPath) {
      await route.fulfill({ json: { id, status: 'in_progress', configuration: { job_role: 'Backend engineer', difficulty: 'beginner', interview_type: 'technical', question_count: 1 }, remaining_seconds: 600, processing: false, current_question: question } }); return true
    }
    if (path === '/api/v1/voice/options/') {
      await route.fulfill({ json: { transcription_enabled: true, provider_label: 'Fixture transcription', audio_retention_hours: 24, draft_retention_hours: 48, max_audio_seconds: 120, max_audio_bytes: 8_000_000, policy_version: 'fixture' } }); return true
    }
    return false
  }, true)
  await page.goto('/interviews/' + id + '/voice')
  const record = page.getByRole('button', { name: 'Start recording' })
  await expect(record).toBeDisabled()
  await page.getByRole('checkbox', { name: /I consent to microphone/ }).check()
  await record.click()
  await expect(page.getByRole('alert')).toContainText('Microphone permission was denied')
  await expect(page.getByLabel(/Your answer/)).toBeEnabled()
})

test('knowledge management is role-gated and supports approved ingestion', async ({ page }) => {
  await fixtures(page, async (path, route) => {
    if (path !== '/api/v1/admin/knowledge/documents/') return false
    const create = route.request().method() === 'POST'
    if (create) expect(route.request().postDataJSON()).toMatchObject({ approved: true, key: 'fixture-guide', topic: 'django' })
    await route.fulfill({ status: create ? 202 : 200, json: create ? { id, status: 'pending' } : paginated })
    return true
  }, true, true)
  await page.goto('/admin/knowledge')
  await page.getByLabel('Title', { exact: true }).fill('Fixture guide')
  await page.getByLabel('Document key').fill('fixture-guide')
  await page.getByLabel('Version', { exact: true }).fill('v1')
  await page.getByLabel('Topic', { exact: true }).selectOption('django')
  await page.getByLabel('License', { exact: true }).fill('CC BY 4.0')
  await page.getByLabel('Document content').fill('Example document for tests.')
  await page.getByRole('checkbox', { name: /I reviewed this source/ }).check()
  await page.getByRole('button', { name: 'Ingest document' }).click()
  await expect(page).toHaveURL(new RegExp('/admin/knowledge/' + id))
})

test('candidate cannot open the administrative workspace', async ({ page }) => {
  await fixtures(page, async () => false, true)
  await page.goto('/admin/knowledge')
  await expect(page).toHaveURL(/\/dashboard$/)
  await expect(page.getByRole('link', { name: 'Knowledge base' })).toHaveCount(0)
})

test('voice transcript is edited at its current revision and confirmed', async ({ page }) => {
  const recordingId = '1557e495-0e3e-444f-9dbe-25bbb939d0b7'
  const revised = 'Pool reusable connections.'
  const saved = { id: recordingId, status: 'review', revision: 1, transcript: 'Pool renewable connections.' }
  let submitted = false
  await fixtures(page, async (path, route) => {
    if (path === sessionPath) {
      await route.fulfill({ json: { id, status: submitted ? 'completed' : 'in_progress', configuration: { job_role: 'Backend engineer', difficulty: 'beginner', interview_type: 'technical', question_count: 1 }, remaining_seconds: 600, processing: false, current_question: submitted ? null : question } }); return true
    }
    if (path === '/api/v1/voice/options/') {
      await route.fulfill({ json: { transcription_enabled: true, max_audio_seconds: 120, max_audio_bytes: 8_000_000, policy_version: 'fixture' } }); return true
    }
    if (path === turn + '/voice/') { await route.fulfill({ json: saved }); return true }
    if (path === turn + '/voice/' + recordingId + '/') {
      expect(route.request().postDataJSON()).toEqual({ text: revised, revision: 1 })
      await route.fulfill({ json: { ...saved, transcript: revised, revision: 2 } }); return true
    }
    if (path === turn + '/voice/' + recordingId + '/confirm/') {
      expect(route.request().postDataJSON()).toEqual({ revision: 2 })
      submitted = true
      await route.fulfill({ status: 202, json: { text: revised } }); return true
    }
    return false
  }, true)
  await page.goto('/interviews/' + id + '/voice')
  const transcript = page.getByLabel('Review transcript', { exact: true })
  await expect(transcript).toHaveValue(saved.transcript)
  await transcript.fill(revised)
  await page.getByRole('button', { name: 'Confirm transcript and submit' }).click()
  await expect(page.getByRole('link', { name: 'View feedback' })).toBeVisible()
})

test('performance shows only server-scored sessions in a labeled cohort', async ({ page }) => {
  await fixtures(page, async (path, route) => {
    if (path === '/api/v1/interviews/') {
      await route.fulfill({ json: { ...paginated, results: [{ id, status: 'completed', ended_at: '2026-11-29T10:00:00Z', configuration: { job_role: 'Backend engineer', interview_type: 'technical', difficulty: 'beginner' } }] } }); return true
    }
    if (path === sessionPath + 'feedback/') {
      await route.fulfill({ json: { average_score: 75, rubric_version: 'v1', scored_answers: 2 } }); return true
    }
    if (path === '/api/v1/learning/progress/') {
      await route.fulfill({ json: { topics: [], skills: [] } }); return true
    }
    return false
  }, true)
  await page.goto('/analytics')
  await expect(page.getByLabel('Scoring cohort')).toHaveValue('Technical · Beginner · v1')
  const table = page.getByRole('table', { name: 'Scored interview sessions' })
  await expect(table.getByRole('columnheader', { name: 'Rubric score / 100' })).toBeVisible()
  await expect(table.getByRole('cell', { name: '75', exact: true })).toBeVisible()
})
