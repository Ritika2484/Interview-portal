const prefix = 'interview-studio:draft:'

export function answerDraftKey(owner: string, id: string, question: string) {
  return `${prefix}${owner}:${id}:${question}`
}

export function readDraft(key: string): string {
  try { return sessionStorage.getItem(key) ?? '' } catch { return '' }
}

export function writeDraft(key: string, text: string) {
  try {
    if (text) sessionStorage.setItem(key, text)
    else sessionStorage.removeItem(key)
  } catch { /* React state still preserves the draft when storage is unavailable. */ }
}

export function clearDrafts(owner: string) {
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith(`${prefix}${owner}:`)) sessionStorage.removeItem(key)
    }
  } catch { /* Browser storage can be disabled. */ }
}
