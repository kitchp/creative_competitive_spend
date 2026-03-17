export type JobStatus = 'pending' | 'running' | 'done' | 'failed'

export interface JobSummary {
  total: number
  ai_count: number
  non_ai_count: number
  unclear_count: number
  detection_rate: number
  source_breakdown: Record<string, number>
}

export interface JobResponse {
  job_id: string
  status: JobStatus
  progress: number
  message: string
  output_ready: boolean
  error: string | null
  summary: JobSummary | null
  created_at: string
  completed_at: string | null
}

export interface ProgressEvent {
  type: 'progress'
  pct: number
  message: string
}

export interface DoneEvent {
  type: 'done'
  summary: JobSummary
}

export interface ErrorEvent {
  type: 'error'
  message: string
}

export type SSEEvent = ProgressEvent | DoneEvent | ErrorEvent

export interface ConfigStatus {
  exists: boolean
  missing_keys: string[]
  complete: boolean
}
