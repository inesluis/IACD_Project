import {
  Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceArea, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from 'recharts'
import { Typography } from '@mui/material'
import { colors } from '../theme.js'
import { hourLabel, kwh } from '../utils/format.js'

const BLOCK_STYLE = {
  pending: { fill: '#7e57c2', fillOpacity: 0.3, stroke: '#5e35b1', strokeDasharray: undefined },
  accepted: { fill: '#008300', fillOpacity: 0.45, stroke: 'none', strokeDasharray: undefined },
  rejected: { fill: '#bdbdbd', fillOpacity: 0.25, stroke: '#9e9e9e', strokeDasharray: '4 3' },
}

// Each recommended cycle is a block from its start to its end hour, drawn on
// top of the baseline. Blocks in the same hours are stacked.
function stackBlocks(hourly, recommendations) {
  const top = hourly.map((h) => h.baseline_kwh)
  return recommendations.map((rec) => {
    const hours = Array.from({ length: rec.end_hour - rec.start_hour }, (_, i) => rec.start_hour + i)
    const base = Math.max(...hours.map((h) => top[h]))
    const height = rec.energy_kwh / hours.length
    hours.forEach((h) => { top[h] = base + height })
    return { ...rec, y1: base, y2: base + height }
  })
}

/**
 * One day, hour by hour: the panels' forecast, the baseline, the recommended
 * cycles (A, B, ...) and, for days that have passed, what was really used.
 */
export default function DayChart({ hourly, recommendations = [], showConsumed = false, height = 320 }) {
  // Each value is drawn in the middle of its hour, so the blocks line up.
  const middle = hourly.map((h) => ({ ...h, x: h.hour + 0.5 }))
  // The first and last hour are repeated at 0h and 24h, so the lines reach both ends.
  const data = [{ ...middle[0], x: 0 }, ...middle, { ...middle[middle.length - 1], x: 24 }]
  const blocks = stackBlocks(hourly, recommendations)

  return (
    <>
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data} margin={{ top: 10, right: 20, bottom: 0, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} />
          <XAxis
            dataKey="x" type="number" domain={[0, 24]} ticks={[0, 4, 8, 12, 16, 20, 24]}
            tickFormatter={hourLabel} tickMargin={10}
          />
          <YAxis width={60} tickMargin={6} tickFormatter={(v) => v.toFixed(1)}
            label={{ value: 'kWh', angle: -90, position: 'insideLeft', offset: 8 }} />
          <Tooltip
            formatter={(value) => (value == null ? '—' : kwh(value))}
            labelFormatter={(x) => {
              const hour = Math.min(Math.floor(x), 23)
              return `${hourLabel(hour)}–${hourLabel(hour + 1)}`
            }}
          />
          <Legend />
          <Area dataKey="solar_kwh" name="Energia dos painéis (estimada)" type="monotone"
            stroke={colors.solar} fill={colors.solarFill} fillOpacity={0.6} />
          {/* "step" changes value on the hour: each point sits mid-hour. */}
          <Line dataKey="baseline_kwh" name="Média da casa (sem máquinas)" type="step" dot={false}
            stroke={colors.baseline} strokeWidth={2} strokeDasharray="5 4" />
          {showConsumed && (
            <Line dataKey="consumed_kwh" name="Consumo deste dia" type="step" dot={false}
              stroke={colors.consumed} strokeWidth={3} />
          )}
          {blocks.map((b) => (
            <ReferenceArea
              key={b.id} x1={b.start_hour} x2={b.end_hour} y1={b.y1} y2={b.y2}
              ifOverflow="extendDomain" {...BLOCK_STYLE[b.status]}
              // Above the block: they are thin, a letter inside would cover the lines.
              label={{ value: b.letter, position: 'top', offset: 14, fill: '#1a0f3c', fontWeight: 700 }}
            />
          ))}
        </ComposedChart>
      </ResponsiveContainer>
      {blocks.length > 0 && (
        <Typography variant="caption" color="text.secondary">
          Blocos A, B, …: máquinas recomendadas (roxo = por decidir, verde = aceite, cinzento = rejeitada).
        </Typography>
      )}
    </>
  )
}
