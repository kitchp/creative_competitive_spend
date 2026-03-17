import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { ConfigStatus } from '../types'

export default function UploadPage() {
  const navigate = useNavigate()
  const fileInputRef = useRef<HTMLInputElement>(null)

  const [file, setFile] = useState<File | null>(null)
  const [email, setEmail] = useState('')
  const [dragging, setDragging] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [configStatus, setConfigStatus] = useState<ConfigStatus | null>(null)

  useEffect(() => {
    api.configStatus().then(setConfigStatus).catch(() => null)
  }, [])

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setDragging(false)
    const dropped = e.dataTransfer.files[0]
    if (dropped && (dropped.name.endsWith('.xlsx') || dropped.name.endsWith('.xls'))) {
      setFile(dropped)
      setError(null)
    } else {
      setError('Please upload an Excel file (.xlsx or .xls)')
    }
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = e.target.files?.[0] ?? null
    if (picked) {
      setFile(picked)
      setError(null)
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!file) return setError('Please select an Excel file.')
    if (!email || !email.includes('@')) return setError('Please enter a valid email address.')

    setSubmitting(true)
    setError(null)
    try {
      const { job_id } = await api.createJob(file, email)
      navigate(`/jobs/${job_id}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start job.')
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Header */}
      <header className="bg-brand-700 text-white shadow-lg">
        <div className="mx-auto max-w-4xl px-6 py-5 flex items-center gap-3">
          <span className="text-2xl">🤖</span>
          <div>
            <h1 className="text-xl font-bold tracking-tight">AI Creative Detection</h1>
            <p className="text-sm text-blue-200">Meta Competitive Spend Categorisation 2.0</p>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-6 py-10 grid gap-8 lg:grid-cols-3">
        {/* Upload form */}
        <div className="lg:col-span-2 space-y-6">
          <form onSubmit={handleSubmit} className="space-y-6">
            {/* Config warning */}
            {configStatus && !configStatus.complete && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
                <strong>Configuration incomplete.</strong> Missing keys in{' '}
                <code>permissions/config.json</code>:{' '}
                {configStatus.missing_keys.join(', ')}
              </div>
            )}

            {/* Drop zone */}
            <div
              className={`rounded-xl border-2 border-dashed p-10 text-center cursor-pointer transition-colors ${
                dragging
                  ? 'border-brand-500 bg-brand-50'
                  : file
                  ? 'border-emerald-400 bg-emerald-50'
                  : 'border-slate-300 hover:border-brand-400 hover:bg-brand-50'
              }`}
              onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
              onDragLeave={() => setDragging(false)}
              onDrop={handleDrop}
              onClick={() => fileInputRef.current?.click()}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".xlsx,.xls"
                className="hidden"
                onChange={handleFileChange}
              />
              {file ? (
                <>
                  <p className="text-4xl">📊</p>
                  <p className="mt-2 font-semibold text-emerald-700">{file.name}</p>
                  <p className="text-sm text-slate-500">
                    {(file.size / 1024 / 1024).toFixed(2)} MB — click to change
                  </p>
                </>
              ) : (
                <>
                  <p className="text-4xl">📂</p>
                  <p className="mt-2 font-semibold text-slate-600">
                    Drop your Excel file here
                  </p>
                  <p className="text-sm text-slate-400">or click to browse (.xlsx / .xls)</p>
                </>
              )}
            </div>

            {/* Email */}
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">
                Email address
              </label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="your.email@example.com"
                className="w-full rounded-lg border border-slate-300 px-4 py-2.5 text-sm shadow-sm focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500"
              />
              <p className="mt-1 text-xs text-slate-400">
                Results will be emailed here once processing completes.
              </p>
            </div>

            {/* Error */}
            {error && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
                {error}
              </div>
            )}

            {/* Submit */}
            <button
              type="submit"
              disabled={submitting || !file || !email}
              className="w-full rounded-lg bg-brand-600 py-3 text-sm font-semibold text-white shadow hover:bg-brand-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              {submitting ? '⏳ Starting pipeline…' : '🚀 Start Processing'}
            </button>
          </form>
        </div>

        {/* Sidebar */}
        <aside className="space-y-5 text-sm">
          <div className="rounded-xl bg-white border border-slate-200 p-5 shadow-sm">
            <h2 className="font-semibold text-slate-800 mb-3">📋 How it works</h2>
            <ol className="space-y-2 text-slate-600 list-decimal list-inside">
              <li>Upload the Vivvix Excel export</li>
              <li>Enter your email address</li>
              <li>Click <strong>Start Processing</strong></li>
              <li>Monitor live progress on the next page</li>
              <li>Download results or receive by email</li>
            </ol>
          </div>

          <div className="rounded-xl bg-white border border-slate-200 p-5 shadow-sm">
            <h2 className="font-semibold text-slate-800 mb-3">🔍 Detection methods</h2>
            <ul className="space-y-1.5 text-slate-600">
              <li>⚡ <strong>Keyword / brand</strong> — instant pre-filter</li>
              <li>🌐 <strong>Browser extraction</strong> — live page text</li>
              <li>🖼 <strong>OCR</strong> — image &amp; video frame analysis</li>
              <li>🤖 <strong>LLM</strong> — GPT context-aware check</li>
            </ul>
          </div>

          <div className="rounded-xl bg-white border border-slate-200 p-5 shadow-sm">
            <h2 className="font-semibold text-slate-800 mb-2">⚙️ Configuration</h2>
            <p className="text-slate-500">
              Ensure <code className="bg-slate-100 px-1 rounded">permissions/config.json</code>{' '}
              contains your Vivvix credentials, OpenAI API key, and SMTP settings.
            </p>
            {configStatus?.complete && (
              <p className="mt-2 text-emerald-600 font-medium">✅ Config looks good</p>
            )}
          </div>
        </aside>
      </main>
    </div>
  )
}
