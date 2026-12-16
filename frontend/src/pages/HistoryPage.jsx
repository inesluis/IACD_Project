import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Box, Stack, TextField, Typography } from '@mui/material'
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { api } from '../api/client.js'
import { ErrorAlert, Loading, PageHeader, Section, StatCard } from '../components/common.jsx'
import { colors } from '../theme.js'
import { addDays, hourLabel, kwh, longDate, percent, shortDate, todayIso, weekday } from '../utils/format.js'

const yAxis = (
  <YAxis width={60} tickMargin={6} tickFormatter={(v) => v.toFixed(1)}
    label={{ value: 'kWh', angle: -90, position: 'insideLeft', offset: 8 }} />
)

function DayDetail({ date }) {
  const day = useQuery({ queryKey: ['historyDay', date], queryFn: () => api.historyDay(date) })
  if (day.error) return <ErrorAlert error={day.error} onRetry={day.refetch} />
  if (!day.data) return <Loading />
  return (
    <ResponsiveContainer width="100%" height={280}>
      <BarChart data={day.data.hourly} margin={{ top: 10, right: 10, bottom: 0, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="hour" tickFormatter={hourLabel} interval={3} />
        {yAxis}
        <Tooltip formatter={(v) => kwh(v)} labelFormatter={(h) => `${hourLabel(h)}–${hourLabel(h + 1)}`} />
        <Legend />
        <Bar dataKey="regular_kwh" name="Consumo regular" stackId="a" fill={colors.regular} />
        <Bar dataKey="scheduled_kwh" name="Consumo programado" stackId="a" fill={colors.scheduled} />
      </BarChart>
    </ResponsiveContainer>
  )
}

export default function HistoryPage() {
  const yesterday = addDays(todayIso(), -1)
  const [start, setStart] = useState(addDays(yesterday, -6))
  const [end, setEnd] = useState(yesterday)
  const [picked, setPicked] = useState(null)
  const validRange = start !== '' && end !== '' && start <= end

  const history = useQuery({
    queryKey: ['history', start, end],
    queryFn: () => api.history(start, end),
    enabled: validRange,
  })

  const days = (history.data?.days ?? []).map((d) => ({ ...d, label: `${weekday(d.date)} ${shortDate(d.date)}` }))
  const selected = days.some((d) => d.date === picked) ? picked : days.at(-1)?.date
  const total = days.reduce((sum, d) => sum + d.regular_kwh + d.scheduled_kwh, 0)
  const scheduled = days.reduce((sum, d) => sum + d.scheduled_kwh, 0)

  return (
    <>
      <PageHeader
        title="Histórico"
        action={
          <Stack direction="row" spacing={2}>
            <TextField label="De" type="date" size="small" value={start} onChange={(e) => setStart(e.target.value)}
              slotProps={{ inputLabel: { shrink: true }, htmlInput: { max: end || yesterday } }} />
            <TextField label="Para" type="date" size="small" value={end} onChange={(e) => setEnd(e.target.value)}
              slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: start, max: yesterday } }} />
          </Stack>
        }
      />
      {!validRange && <Typography color="error">A data “De” tem de ser antes da data “Para”.</Typography>}
      <ErrorAlert error={history.error} onRetry={history.refetch} />
      {validRange && history.isPending && <Loading />}
      {history.data && days.length === 0 && (
        <Typography color="text.secondary">Não há dados neste intervalo.</Typography>
      )}
      {days.length > 0 && (
        <>
          <Box sx={{ display: 'grid', gap: 2, mb: 3, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' } }}>
            <StatCard label="Consumo total" value={kwh(Math.round(total * 10) / 10)} />
            <StatCard label="Programado pelo SolarCast" value={percent(total ? scheduled / total : 0)}
              hint={kwh(Math.round(scheduled * 10) / 10)} />
          </Box>

          <Section title={`Por dia, de ${shortDate(days[0].date)} a ${shortDate(days.at(-1).date)}`}>
            <ResponsiveContainer width="100%" height={280}>
              <BarChart
                data={days}
                margin={{ top: 10, right: 10, bottom: 0, left: 0 }}
                onClick={(state) => state?.activePayload && setPicked(state.activePayload[0].payload.date)}
                style={{ cursor: 'pointer' }}
              >
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="label" />
                {yAxis}
                <Tooltip formatter={(v) => kwh(v)} />
                <Legend />
                <Bar dataKey="regular_kwh" name="Consumo regular" stackId="a" fill={colors.regular}>
                  {days.map((d) => <Cell key={d.date} fillOpacity={d.date === selected ? 1 : 0.5} />)}
                </Bar>
                <Bar dataKey="scheduled_kwh" name="Consumo programado" stackId="a" fill={colors.scheduled}>
                  {days.map((d) => <Cell key={d.date} fillOpacity={d.date === selected ? 1 : 0.5} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
            <Typography variant="caption" color="text.secondary">Carrega num dia para ver as horas.</Typography>
          </Section>

          <Section title={`${weekday(selected)}, ${longDate(selected)}, hora a hora`}>
            <DayDetail key={selected} date={selected} />
          </Section>
        </>
      )}
    </>
  )
}
