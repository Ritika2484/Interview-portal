import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter } from 'react-router-dom'
import { AuthProvider } from './auth'
import { retryRead } from './api/client'
import { App } from './App'
import './index.css'

const query = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 10_000, retry: retryRead },
    mutations: { retry: false },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={query}><BrowserRouter><AuthProvider><App /></AuthProvider></BrowserRouter></QueryClientProvider></StrictMode>,
)
