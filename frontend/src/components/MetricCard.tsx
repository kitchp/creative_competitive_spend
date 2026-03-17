interface Props {
  label: string
  value: string | number
  sub?: string
  accent?: 'blue' | 'green' | 'amber' | 'slate'
}

const accentMap: Record<string, string> = {
  blue: 'border-blue-500 bg-blue-50 text-blue-700',
  green: 'border-emerald-500 bg-emerald-50 text-emerald-700',
  amber: 'border-amber-500 bg-amber-50 text-amber-700',
  slate: 'border-slate-300 bg-slate-50 text-slate-700',
}

export default function MetricCard({ label, value, sub, accent = 'slate' }: Props) {
  return (
    <div className={`rounded-xl border-l-4 p-5 shadow-sm ${accentMap[accent]}`}>
      <p className="text-sm font-medium opacity-70">{label}</p>
      <p className="mt-1 text-3xl font-bold">{value}</p>
      {sub && <p className="mt-1 text-xs opacity-60">{sub}</p>}
    </div>
  )
}
