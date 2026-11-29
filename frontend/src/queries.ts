import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { endpoint, isProcessing, jobs, pageSearch, request, resumes } from './api/client'
import type { Api, Page } from './api/client'

export function usePage<T>(base: string, cursor = '', poll = false) {
  const search = pageSearch(base, cursor)
  return useQuery({
    queryKey: [base, search],
    queryFn: ({ signal }) => request<Page<T>>(base + search, { signal }),
    placeholderData: keepPreviousData,
    refetchInterval: poll ? 3000 : false,
  })
}

export function useDocumentOptions() {
  const resumeList = usePage<Api['ResumeSummary']>(resumes, '?page_size=100')
  const jobList = usePage<Api['JobSummary']>(jobs, '?page_size=100')
  return { resumeList, jobList }
}

export const job = (id: string) => endpoint('/api/v1/job-descriptions/{id}/', { id })
export const resume = (id: string) => endpoint('/api/v1/resumes/{id}/', { id })
export function useAnalysis<T extends { status?: string }>(path: string, enabled: boolean) {
  return useQuery({
    queryKey: [path], enabled,
    queryFn: ({ signal }) => request<T>(path, { signal }),
    refetchInterval: query => isProcessing(query.state.data?.status) ? 2500 : false,
  })
}
