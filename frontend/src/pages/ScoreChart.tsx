import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

export default function ScoreChart({ data }: { data: { date: string; score: number }[] }) {
  return <div className="chart" aria-hidden="true">
    <ResponsiveContainer width="100%" height={280}><BarChart data={data} accessibilityLayer={false}>
      <CartesianGrid vertical={false} stroke="var(--line)" />
      <XAxis dataKey="date" tick={{ fill: 'var(--muted)', fontSize: 12 }} />
      <YAxis domain={[0, 100]} tick={{ fill: 'var(--muted)' }} label={{ value: 'Rubric score / 100', angle: -90, position: 'insideLeft', fill: 'var(--muted)' }} />
      <Tooltip contentStyle={{ background: 'var(--surface)', borderColor: 'var(--line)', color: 'var(--text)' }} />
      <Bar dataKey="score" name="Rubric score / 100" fill="var(--accent)" radius={[6, 6, 0, 0]} maxBarSize={56} />
    </BarChart></ResponsiveContainer>
  </div>
}
