import {
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

interface Props {
  breakdown: Record<string, number>
}

const COLORS = [
  '#2563eb', '#10b981', '#f59e0b', '#8b5cf6', '#ef4444',
  '#06b6d4', '#84cc16', '#f97316',
]

export default function MethodsChart({ breakdown }: Props) {
  const data = Object.entries(breakdown)
    .sort(([, a], [, b]) => b - a)
    .map(([name, count]) => ({ name, count }))

  if (!data.length) {
    return <p className="text-sm text-slate-400">No detection method data.</p>
  }

  return (
    <ResponsiveContainer width="100%" height={Math.max(160, data.length * 44)}>
      <BarChart
        data={data}
        layout="vertical"
        margin={{ top: 4, right: 24, left: 8, bottom: 4 }}
      >
        <XAxis type="number" tick={{ fontSize: 12 }} />
        <YAxis
          type="category"
          dataKey="name"
          width={200}
          tick={{ fontSize: 12 }}
          tickFormatter={(v: string) =>
            v.length > 32 ? v.slice(0, 30) + '…' : v
          }
        />
        <Tooltip
          formatter={(val: number) => [val, 'creatives']}
          contentStyle={{ fontSize: 13, borderRadius: 8 }}
        />
        <Bar dataKey="count" radius={[0, 4, 4, 0]}>
          {data.map((_, i) => (
            <Cell key={i} fill={COLORS[i % COLORS.length]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}
