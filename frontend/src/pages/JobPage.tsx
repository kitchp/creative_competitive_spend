import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api/client'
import MetricCard from '../components/MetricCard'
import MethodsChart from '../components/MethodsChart'
import type { JobResponse, JobSummary, SSEEvent } from '../types'

// ---------------------------------------------------------------------------
// Progress bar
// ---------------------------------------------------------------------------
function ProgressBar({ pct }: { pct: number }) {
  return (
    <div className="w-full bg-slate-100 rounded-full h-3 overflow-hidden">
      <div
        className="h-3 rounded-full bg-gradient-to-r from-brand-500 to-brand-700 animate-progress"
        style={{ width: `${pct}%` }}
      />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Results dashboard (shown when status === 'done')
// ---------------------------------------------------------------------------
function ResultsDashboard({
  summary,
  jobId,
  email,
}: {
  summary: JobSummary
  jobId: string
  email?: string
}) {
  const [resending, setResending] = useState(false)
  const [resendMsg, setResendMsg] = useState<string | null>(null)

  const handleResend = async () => {
    setResending(true)
    setResendMsg(null)
    try {
      const { message } = await api.resendEmail(jobId, email)
      setResendMsg(message)
    } catch (err) {
      setResendMsg(err instanceof Error ? err.message : 'Failed to resend')
    } finally {
      setResending(false)
    }
  }

  return (
    <div className="space-y-6">
      {/* Metrics */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <MetricCard
          label="Total processed"
          value={summary.total.toLocaleString()}
          accent="slate"
        />
        <MetricCard
          label="AI detected"
          value={summary.ai_count.toLocaleString()}
          sub={`${summary.detection_rate}% of total`}
          accent="blue"
        />
        <MetricCard
          label="Non-AI"
          value={summary.non_ai_count.toLocaleString()}
          accent="green"
        />
        <MetricCard
          label="Unclear (radio)"
          value={summary.unclear_count.toLocaleString()}
          accent="amber"
        />
      </div>

      {/* Chart */}
      {Object.keys(summary.source_breakdown).length > 0 && (
        <div className="rounded-xl bg-white border border-slate-200 p-6 shadow-sm">
          <h3 className="text-sm font-semibold text-slate-700 mb-4">
            Detection method breakdown
          </h3>
          <MethodsChart breakdown={summary.source_breakdown} />
        </div>
      )}

      {/* Actions */}
      <div className="flex flex-wrap gap-3">
        <a
          href={api.downloadUrl(jobId)}
          download
          className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white shadow hover:bg-brand-700 transition-colors"
        >
          📥 Download Results (Excel)
        </a>
        <button
          onClick={handleResend}
          disabled={resending}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-5 py-2.5 text-sm font-semibold text-slate-700 shadow-sm hover:bg-slate-50 disabled:opacity-40 transition-colors"
        >
          {resending ? '⏳ Sending…' : '📧 Re-send email'}
        </button>
        <Link
          to="/"
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-5 py-2.5 text-sm font-semibold text-slate-700 shadow-sm hover:bg-slate-50 transition-colors"
        >
          ↩ New job
        </Link>
      </div>

      {resendMsg && (
        <p className="text-sm text-emerald-600 font-medium">{resendMsg}</p>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------
export default function JobPage() {
  const { jobId } = useParams<{ jobId: string }>()
  const [job, setJob] = useState<JobResponse | null>(null)
  const [fetchError, setFetchError] = useState<string | null>(null)
  const [logLines, setLogLines] = useState<string[]>([])
  const logRef = useRef<HTMLDivElement>(null)
  const esRef = useRef<EventSource | null>(null)

  // Initial fetch to hydrate state (handles page refresh)
  useEffect(() => {
    if (!jobId) return
    // `cancelled` guards against React StrictMode's double-mount: if this
    // effect is cleaned up before getJob resolves, we discard the result
    // and no EventSource is opened for the dead mount.
    let cancelled = false

    api
      .getJob(jobId)
      .then((j) => {
        if (cancelled) return
        setJob(j)
        if (j.status === 'done' || j.status === 'failed') return
        openStream(jobId)
      })
      .catch((err) => {
        if (!cancelled) setFetchError(err.message)
      })

    return () => {
      cancelled = true
      esRef.current?.close()
      esRef.current = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId])

  // Auto-scroll log
  useEffect(() => {
    if (logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight
    }
  }, [logLines])

  function openStream(id: string) {
    esRef.current?.close()
    const es = new EventSource(api.streamUrl(id))
    esRef.current = es

    es.onmessage = (e: MessageEvent) => {
      try {
        const evt = JSON.parse(e.data as string) as SSEEvent
        handleSSEEvent(evt)
      } catch {
        // ignore malformed events
      }
    }

    es.onerror = () => {
      // Connection dropped — fall back to polling
      es.close()
      pollUntilDone(id)
    }
  }

  function handleSSEEvent(evt: SSEEvent) {
    if (evt.type === 'progress') {
      setJob((prev) =>
        prev
          ? { ...prev, status: 'running', progress: evt.pct, message: evt.message }
          : prev,
      )
      setLogLines((l) => [...l, `[${timestamp()}] ${evt.message}`])
    } else if (evt.type === 'done') {
      esRef.current?.close()
      api.getJob(jobId!).then(setJob).catch(() => null)
    } else if (evt.type === 'error') {
      esRef.current?.close()
      setJob((prev) =>
        prev
          ? { ...prev, status: 'failed', error: evt.message }
          : prev,
      )
    }
  }

  function pollUntilDone(id: string) {
    const interval = setInterval(async () => {
      try {
        const j = await api.getJob(id)
        setJob(j)
        if (j.status === 'done' || j.status === 'failed') {
          clearInterval(interval)
        }
      } catch {
        clearInterval(interval)
      }
    }, 3000)
  }

  function timestamp() {
    return new Date().toLocaleTimeString()
  }

  // Loading
  if (!job && !fetchError) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center">
        <p className="text-slate-500 animate-pulse">Loading job…</p>
      </div>
    )
  }

  // Error fetching job
  if (fetchError) {
    return (
      <div className="min-h-screen bg-slate-50 flex flex-col items-center justify-center gap-4">
        <p className="text-red-600 font-semibold">Failed to load job: {fetchError}</p>
        <Link to="/" className="text-brand-600 hover:underline text-sm">
          ← Back to upload
        </Link>
      </div>
    )
  }

  const isDone = job!.status === 'done'
  const isFailed = job!.status === 'failed'
  const isRunning = job!.status === 'running' || job!.status === 'pending'

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Header */}
      <header className="bg-brand-700 text-white shadow-lg">
        <div className="mx-auto max-w-4xl px-6 py-5 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <span className="text-2xl">🤖</span>
            <div>
              <h1 className="text-xl font-bold tracking-tight">AI Creative Detection</h1>
              <p className="text-sm text-blue-200">
                Job{' '}
                <code className="font-mono text-blue-100">{jobId?.slice(0, 8)}</code>
              </p>
            </div>
          </div>
          <Link to="/" className="text-sm text-blue-200 hover:text-white transition-colors">
            ← New job
          </Link>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-6 py-10 space-y-8">
        {/* Status card */}
        <div className="rounded-xl bg-white border border-slate-200 p-6 shadow-sm space-y-4">
          {/* Status badge */}
          <div className="flex items-center justify-between">
            <StatusBadge status={job!.status} />
            <span className="text-xs text-slate-400">
              Started {new Date(job!.created_at).toLocaleTimeString()}
            </span>
          </div>

          {/* Progress bar */}
          <ProgressBar pct={isDone ? 100 : job!.progress} />

          <div className="flex items-center justify-between text-sm">
            <p className="text-slate-600">{job!.message || 'Waiting to start…'}</p>
            <span className="font-semibold text-slate-700 tabular-nums">
              {isDone ? 100 : job!.progress}%
            </span>
          </div>

          {/* Failed error */}
          {isFailed && job!.error && (
            <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
              <strong>Error:</strong> {job!.error}
            </div>
          )}
        </div>

        {/* Live log (only while running) */}
        {isRunning && logLines.length > 0 && (
          <div className="rounded-xl bg-slate-900 p-4 shadow-sm">
            <p className="text-xs text-slate-400 mb-2 font-mono uppercase tracking-wide">
              Live log
            </p>
            <div
              ref={logRef}
              className="max-h-40 overflow-y-auto space-y-0.5 text-xs font-mono text-slate-300"
            >
              {logLines.map((line, i) => (
                <p key={i}>{line}</p>
              ))}
            </div>
          </div>
        )}

        {/* Results dashboard */}
        {isDone && job!.summary && (
          <ResultsDashboard
            summary={job!.summary}
            jobId={jobId!}
            email={job!.summary ? undefined : undefined}
          />
        )}

        {/* Failed — back link */}
        {isFailed && (
          <div className="flex gap-4">
            <Link
              to="/"
              className="rounded-lg bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-700 transition-colors"
            >
              ↩ Try again
            </Link>
          </div>
        )}
      </main>
    </div>
  )
}

function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    pending: 'bg-slate-100 text-slate-600',
    running: 'bg-blue-100 text-blue-700 animate-pulse',
    done: 'bg-emerald-100 text-emerald-700',
    failed: 'bg-red-100 text-red-700',
  }
  const label: Record<string, string> = {
    pending: '⏳ Pending',
    running: '⚙️ Running',
    done: '✅ Complete',
    failed: '❌ Failed',
  }
  return (
    <span className={`rounded-full px-3 py-1 text-xs font-semibold ${map[status] ?? ''}`}>
      {label[status] ?? status}
    </span>
  )
}
