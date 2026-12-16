import { Link as RouterLink } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Box, Chip, Link } from '@mui/material'
import PlaceOutlinedIcon from '@mui/icons-material/PlaceOutlined'
import {
  Area, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { api } from '../api/client.js'
import { useMe } from '../auth/AuthContext.jsx'
import { ErrorAlert, Loading, PageHeader, Section, StatCard, WeatherCredit } from '../components/common.jsx'
import { colors } from '../theme.js'
import { eur, kwh, shortDate } from '../utils/format.js'

function timeTick(time) {
  const hour = time.slice(11, 13)
  return hour === '00' ? shortDate(time.slice(0, 10)) : `${hour}h`
}

function Savings({ value }) {
  if (value != null) return eur(value)
  return '—'
}

export default function HomePage() {
  const me = useMe()
  const dashboard = useQuery({ queryKey: ['dashboard'], queryFn: api.dashboard })
  const installation = me.data?.installation
  const noTariff = dashboard.data && dashboard.data.savings_last_24h_eur == null
  const tariffHint = noTariff && (
    <>Define o tarifário no <Link component={RouterLink} to="/perfil">Perfil</Link></>
  )

  return (
    <>
      <PageHeader
        title={me.data ? `Olá, ${me.data.name}` : 'Olá'}
        subtitle="O consumo da tua casa e a produção dos painéis."
        action={installation && (
          <Chip
            icon={<PlaceOutlinedIcon />}
            variant="outlined"
            label={`${installation.latitude.toFixed(2)}, ${installation.longitude.toFixed(2)} · ${installation.kwp} kWp`}
          />
        )}
      />

      <ErrorAlert error={dashboard.error} onRetry={dashboard.refetch} />
      {dashboard.isPending && <Loading />}
      {dashboard.data && (
        <>
          <Box sx={{ display: 'grid', gap: 2, mb: 3, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: 'repeat(4, 1fr)' } }}>
            <StatCard label="Poupança nas últimas 24h" value={<Savings value={dashboard.data.savings_last_24h_eur} />}
              hint={tariffHint} />
            <StatCard label="Poupança na última semana" value={<Savings value={dashboard.data.savings_last_week_eur} />}
              hint={tariffHint} />
            <StatCard label="Ganho com as recomendações (7 dias)" value={kwh(dashboard.data.gain_last_week_kwh)}
              hint={dashboard.data.gain_last_week_eur == null
                ? 'mais sol aproveitado'
                : `${eur(dashboard.data.gain_last_week_eur)} a mais`} />
            <StatCard label="Máquinas registadas" value={dashboard.data.num_appliances}
              hint={<Link component={RouterLink} to="/maquinas">Ver máquinas</Link>} />
          </Box>

          <Section title="Últimas 48 horas">
            <ResponsiveContainer width="100%" height={320}>
              <ComposedChart data={dashboard.data.hourly} margin={{ top: 10, right: 10, bottom: 0, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="time" tickFormatter={timeTick} interval={5} tickMargin={10} />
                <YAxis width={60} tickMargin={6} tickFormatter={(v) => v.toFixed(1)}
                  label={{ value: 'kWh', angle: -90, position: 'insideLeft', offset: 8 }} />
                <Tooltip
                  formatter={(value) => kwh(value)}
                  labelFormatter={(time) => `${shortDate(time.slice(0, 10))} ${time.slice(11, 13)}h`}
                />
                <Legend />
                <Area dataKey="solar_kwh" name="Painéis" type="monotone"
                  stroke={colors.solar} fill={colors.solarFill} fillOpacity={0.6} />
                <Line dataKey="consumption_kwh" name="Consumo" type="monotone" dot={false}
                  stroke={colors.consumption} strokeWidth={2} />
              </ComposedChart>
            </ResponsiveContainer>
            <WeatherCredit />
          </Section>
        </>
      )}
    </>
  )
}
