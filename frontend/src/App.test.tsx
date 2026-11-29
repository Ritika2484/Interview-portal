import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { App } from './App'
import { AuthContext } from './auth'
import { TextTurn } from './pages/interviews'
import { answerDraftKey, readDraft } from './drafts'
import { pageSearch, safeExternal } from './api/client'

function renderRoute(path: string) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={[path]}><AuthContext.Provider value={{ user: null, error: null, expired: false, signIn: vi.fn(), signOut: vi.fn(), clearSession: vi.fn(), reload: vi.fn() }}>
      <App />
    </AuthContext.Provider></MemoryRouter>
  </QueryClientProvider>)
}

describe('workspace components', () => {
  it('links to account creation and supports keyboard theme switching', async () => {
    renderRoute('/')
    expect(screen.getByRole('link', { name: 'Create your account' })).toHaveAttribute('href', '/register')
    const toggle = screen.getByRole('button', { name: /switch to .* theme/i })
    toggle.focus()
    await userEvent.keyboard('{Enter}')
    expect(document.documentElement.dataset.theme).toBe('dark')
  })

  it('redirects unauthenticated candidates to the login form', async () => {
    renderRoute('/interviews')
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeVisible()
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password')
  })

  it('keeps an answer draft after a transport failure and sends one CSRF header on retry', async () => {
    sessionStorage.clear()
    const question = { id: 'q1', position: 1, prompt: 'Explain connection pooling.', source: 'local', follow_up_to: null, created_at: '2026-11-29', planned_topic: 'sql', planned_difficulty: 'beginner' } as const
    const saved = vi.fn()
    const fetcher = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(Response.json({ csrf_token: 'first' }))
      .mockRejectedValueOnce(new TypeError('offline'))
      .mockResolvedValueOnce(Response.json({ csrf_token: 'rotated' }))
      .mockResolvedValueOnce(Response.json({ id: 'answer' }))
    try {
      render(<TextTurn owner="candidate" id="session" question={question} onSaved={saved} />)
      await userEvent.type(screen.getByLabelText(/your answer/i), 'Reuse open connections.')
      await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the server')
      expect(readDraft(answerDraftKey('candidate', 'session', question.id))).toBe('Reuse open connections.')
      await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
      expect(await screen.findByRole('status')).toHaveTextContent('Answer saved')
      expect(saved).toHaveBeenCalledTimes(1)
      expect(fetcher.mock.calls[1][1]?.body).toBe(fetcher.mock.calls[3][1]?.body)
      expect([...(fetcher.mock.calls[3][1]?.headers as Headers).entries()].filter(([key]) => key.includes('csrf'))).toEqual([['x-csrftoken', 'rotated']])
      expect(readDraft(answerDraftKey('candidate', 'session', question.id))).toBe('')
    } finally {
      fetcher.mockRestore()
    }
  })

  it('only permits web citation links without embedded credentials', () => {
    expect(safeExternal('javascript:alert(1)')).toBeUndefined()
    expect(safeExternal('https://user:secret@example.com/')).toBeUndefined()
    expect(safeExternal('https://example.com/reference')).toBe('https://example.com/reference')
  })

  it('extracts the Django cursor without following the upstream origin', () => {
    expect(pageSearch('/api/v1/interviews/', 'http://django:8000/api/v1/interviews/?cursor=cD0%3D')).toBe('?cursor=cD0%3D')
    expect(pageSearch('/api/v1/interviews/', 'http://django:8000/api/v1/admin/account-stats/?cursor=wrong')).toBe('')
  })
})
