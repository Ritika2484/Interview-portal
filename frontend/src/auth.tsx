import { createContext, useContext, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, endpoint, me, request } from './api/client'
import type { Api } from './api/client'
import { clearDrafts } from './drafts'

export const accountKey = ['account']

function clearPrivateQueries(cache: ReturnType<typeof useQueryClient>) {
  const privateQueries = { predicate: (query: { queryKey: readonly unknown[] }) => query.queryKey[0] !== accountKey[0] }
  void cache.cancelQueries(privateQueries)
  cache.removeQueries(privateQueries)
  cache.getMutationCache().clear()
}

type Session = {
  user: Api['Account'] | null | undefined
  error: Error | null
  expired: boolean
  signIn: (data: Api['Login']) => Promise<Api['Account']>
  signOut: (everywhere?: boolean) => Promise<void>
  clearSession: () => void
  reload: () => void
}

export const AuthContext = createContext<Session | null>(null)

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error('AuthProvider is required.')
  return context
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const cache = useQueryClient()
  const [expired, setExpired] = useState(false)
  const account = useQuery<Api['Account'] | null>({
    queryKey: accountKey, staleTime: 30_000,
    refetchInterval: query => query.state.data ? 60_000 : false,
    queryFn: async ({ signal }) => {
      try { return await request<Api['Account']>(me, { signal }) }
      catch (error) {
        if (error instanceof ApiError && (error.status === 401 || error.code === 'NOT_AUTHENTICATED')) return null
        throw error
      }
    },
    refetchIntervalInBackground: false,
  })

  useEffect(() => {
    function onExpired() {
      if (!cache.getQueryData(accountKey)) return
      setExpired(true)
      clearPrivateQueries(cache)
      cache.setQueryData(accountKey, null)
    }
    window.addEventListener('interview:session-expired', onExpired)
    return () => window.removeEventListener('interview:session-expired', onExpired)
  }, [cache])

  function clearSession() {
    const user = cache.getQueryData<Api['Account']>(accountKey)
    if (user) clearDrafts(user.id)
    setExpired(false)
    clearPrivateQueries(cache)
    cache.setQueryData(accountKey, null)
  }

  async function signIn(payload: Api['Login']) {
    const { user } = await request<Api['LoginOutput']>(endpoint('/api/v1/auth/login/'), { method: 'POST', payload, public: true })
    await cache.cancelQueries({ queryKey: accountKey })
    clearPrivateQueries(cache)
    setExpired(false)
    cache.setQueryData(accountKey, user)
    return user
  }

  async function signOut(everywhere = false) {
    await request<void>(everywhere ? endpoint('/api/v1/auth/logout-all/') : endpoint('/api/v1/auth/logout/'), { method: 'POST', payload: {} })
    clearSession()
  }

  return <AuthContext.Provider value={{
    user: account.data, error: account.error, expired, signIn, signOut, clearSession,
    reload: () => { void account.refetch() },
  }}>{children}</AuthContext.Provider>
}
