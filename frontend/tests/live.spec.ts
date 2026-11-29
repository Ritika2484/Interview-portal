import { randomBytes, randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'

test('candidate registration, Mailpit verification, practice, learning and account deletion through Django', async ({ page, request }) => {
  test.skip(process.env.PLAYWRIGHT_LIVE !== '1', 'Requires the local Django and Mailpit containers.')
  test.setTimeout(100_000)
  const email = `frontend-smoke-${randomUUID()}@example.invalid`
  const password = randomBytes(24).toString('base64url')
  const mail = process.env.PLAYWRIGHT_MAILPIT ?? 'http://127.0.0.1:8025'
  let messageId: string | undefined

  try {
    await page.goto('/register')
    await page.getByLabel('Display name').fill('Frontend Smoke')
    await page.getByLabel('Email').fill(email)
    await page.getByLabel('Password', { exact: true }).fill(password)
    await page.getByRole('checkbox', { name: /accept the platform policy/i }).check()
    await page.getByRole('button', { name: 'Create your account' }).click()
    await expect(page.getByRole('status')).toContainText('verification instructions')

    let token = ''
    await expect.poll(async () => {
      const response = await request.get(mail + '/api/v1/messages')
      if (!response.ok()) return false
      const listing: { messages: { ID: string; Subject: string; To: { Address: string }[] }[] } = await response.json()
      messageId = listing.messages.find(message => message.Subject === 'Verify your email' && message.To.some(to => to.Address === email))?.ID
      if (!messageId) return false
      const details = await (await request.get(mail + '/api/v1/message/' + messageId)).json()
      token = /Token: ([A-Za-z0-9_-]{43})/.exec(details.Text)?.[1] ?? ''
      return Boolean(token)
    }, { timeout: 30_000 }).toBe(true)

    await page.goto('/verify-email#token=' + token)
    await expect(page).toHaveURL(/\/verify-email$/)
    await page.getByRole('button', { name: 'Verify your email' }).click()
    await expect(page.getByText('Email verified.')).toBeVisible()
    await page.getByRole('link', { name: 'Back to sign in' }).click()
    await page.getByLabel('Email').fill(email)
    await page.getByLabel('Password', { exact: true }).fill(password)
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await page.getByRole('heading', { name: 'Set up your profile' }).waitFor()
    await page.getByLabel('Target job role').fill('Backend engineer')
    await page.getByRole('button', { name: 'Save profile' }).click()
    await expect(page.getByRole('heading', { name: 'Welcome, Frontend' })).toBeVisible()

    await page.goto('/jobs')
    await page.getByLabel('Job description', { exact: true }).fill('Backend engineer. Build REST APIs using Django, PostgreSQL, and Python. Required skills include unit testing and SQL.')
    await page.getByRole('button', { name: 'Analyze job description' }).click()
    await expect(page.getByRole('heading', { name: 'Job analysis' })).toBeVisible()
    await expect(page.getByText('Completed', { exact: true }).first()).toBeVisible({ timeout: 25_000 })

    await page.goto('/interviews/new')
    await page.getByLabel('Number of questions').fill('1')
    await page.getByRole('button', { name: 'Create interview' }).click()
    await page.getByRole('button', { name: 'Start interview' }).click()
    await page.getByLabel(/Your answer/).fill('Use appropriate transactions, input validation, and resource limits. Verify behavior with integration tests.')
    await page.getByRole('button', { name: 'Submit answer' }).click()
    await page.getByRole('link', { name: 'View feedback' }).click()
    await expect(page.getByRole('heading', { name: 'Interview feedback' })).toBeVisible()
    await expect(page.getByText('Use appropriate transactions, input validation, and resource limits.', { exact: false })).toBeVisible()

    await page.goto('/learning')
    await page.getByLabel('Study duration').selectOption('7')
    await page.getByRole('button', { name: 'Create learning plan' }).click()
    await expect(page.getByRole('heading', { name: 'Study tasks' })).toBeVisible()
    const firstTask = page.getByRole('heading', { name: 'Study tasks' }).locator('..').getByRole('checkbox').first()
    await firstTask.click()
    await expect(firstTask).toBeChecked()

    await page.goto('/settings')
    await page.getByRole('button', { name: 'Delete account', exact: true }).click()
    await page.getByLabel('Current password').fill(password)
    await page.getByRole('checkbox', { name: /confirm deletion of my account/i }).check()
    await page.getByRole('button', { name: 'Confirm deletion' }).click()
    await expect(page.getByRole('heading', { name: 'Deletion request' })).toBeVisible()
    await expect(page.getByText(/Account deletion · Completed/)).toBeVisible({ timeout: 20_000 })
  } finally {
    // Use only the browser's synthetic account and its matching verification email for cleanup.
    const csrf = await page.request.get('/api/v1/auth/csrf/').catch(() => null)
    const me = await page.request.get('/api/v1/me/').catch(() => null)
    if (csrf?.ok() && me?.ok() && (await me.json()).email === email) {
      const csrfToken = (await csrf.json()).csrf_token
      await page.request.post('/api/v1/auth/reauthenticate/', { headers: { 'X-CSRFToken': csrfToken }, data: { password } })
      await page.request.delete('/api/v1/me/', { headers: { 'X-CSRFToken': csrfToken }, data: { confirmation: 'delete-account' } })
    }
    if (messageId) await request.delete(mail + '/api/v1/messages', { data: { IDs: [messageId] } })
  }
})
