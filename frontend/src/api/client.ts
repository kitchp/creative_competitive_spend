import type { ConfigStatus, JobResponse } from '../types'

const BASE = import.meta.env.VITE_API_URL ?? ''

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText)
    throw new Error(text || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  /** Upload an Excel file and create a new pipeline job. */
  createJob: async (file: File, email: string): Promise<{ job_id: string; status: string }> => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('email', email)
    const res = await fetch(`${BASE}/api/jobs`, { method: 'POST', body: fd })
    return handleResponse<{ job_id: string; status: string }>(res)
  },

  /** Fetch current job state (status, progress, summary). */
  getJob: async (jobId: string): Promise<JobResponse> => {
    const res = await fetch(`${BASE}/api/jobs/${jobId}`)
    return handleResponse<JobResponse>(res)
  },

  /** URL to open an EventSource SSE stream for a job. */
  streamUrl: (jobId: string) => `${BASE}/api/jobs/${jobId}/stream`,

  /** URL to trigger a direct file download for a completed job. */
  downloadUrl: (jobId: string) => `${BASE}/api/jobs/${jobId}/download`,

  /** Re-send the results email (optionally to a different address). */
  resendEmail: async (jobId: string, email?: string): Promise<{ ok: boolean; message: string }> => {
    const res = await fetch(`${BASE}/api/jobs/${jobId}/email`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: email ?? null }),
    })
    return handleResponse<{ ok: boolean; message: string }>(res)
  },

  /** Check whether the server-side config.json is present and populated. */
  configStatus: async (): Promise<ConfigStatus> => {
    const res = await fetch(`${BASE}/api/config/status`)
    return handleResponse<ConfigStatus>(res)
  },

  /** Write (partial) credentials to the server-side config.json. */
  updateConfig: async (values: Record<string, string | number>): Promise<void> => {
    const res = await fetch(`${BASE}/api/config`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(values),
    })
    await handleResponse<unknown>(res)
  },
}
