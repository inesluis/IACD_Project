import { Link as RouterLink, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, AlertTitle, Avatar, Badge, Box, Button, Chip, Divider, IconButton, Link, List, ListItem, ListItemAvatar,
  ListItemText, Stack, Tab, Tabs, Typography,
} from '@mui/material'
import AutorenewIcon from '@mui/icons-material/Autorenew'
import BlockIcon from '@mui/icons-material/Block'
import CheckIcon from '@mui/icons-material/Check'
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import CloseIcon from '@mui/icons-material/Close'
import { api } from '../api/client.js'
import DayChart from '../components/DayChart.jsx'
import { ErrorAlert, Loading, PageHeader, Section, StatCard } from '../components/common.jsx'
import { addDays, eur, hourLabel, kwh, longDate, percent, shortDate, weekday } from '../utils/format.js'
import { weekTitle } from './WeekSelectionPage.jsx'

const SOURCE = {
  satellite: 'Sol: estimado com o tempo que fez (satélite).',
  forecast: 'Sol: estimado com a previsão do tempo.',
}

const STATUS = {
  pending: { label: 'Por decidir', color: 'default' },
  accepted: { label: 'Aceite', color: 'success' },
  rejected: { label: 'Rejeitada', color: 'error' },
  skipped: { label: 'Não usada', color: 'warning' },
}

function RecommendationItem({ rec, onDecide, busy }) {
  const status = rec.locked && rec.status === 'pending'
    ? { label: 'Sem resposta', color: 'default' }
    : STATUS[rec.status]
  return (
    <ListItem
      sx={{ flexWrap: 'wrap', gap: 1, px: 0 }}
    >
      <ListItemAvatar>
        <Avatar sx={{ bgcolor: ['rejected', 'skipped'].includes(rec.status) ? 'grey.400' : 'primary.main' }}>{rec.letter}</Avatar>
      </ListItemAvatar>
      <ListItemText
        sx={{ flex: '1 1 240px' }}
        primary={`${rec.appliance} · ${hourLabel(rec.start_hour)}–${hourLabel(rec.end_hour)}`}
        secondary={`${rec.type_label} · ${kwh(rec.energy_kwh)} · ${percent(rec.solar_share)} com energia solar`}
      />
      <Stack direction="row" spacing={1} alignItems="center">
        <Chip size="small" label={status.label} color={status.color} variant={rec.status === 'pending' ? 'outlined' : 'filled'} />
        {!rec.locked && (
          <>
            <Button size="small" variant={rec.status === 'accepted' ? 'contained' : 'outlined'} color="success"
              startIcon={<CheckIcon />} disabled={busy || rec.status === 'accepted'}
              onClick={() => onDecide(rec.id, 'accepted')}>
              Aceitar
            </Button>
            <Button size="small" variant={rec.status === 'rejected' ? 'contained' : 'outlined'} color="error"
              startIcon={<CloseIcon />} disabled={busy || rec.status === 'rejected'}
              onClick={() => onDecide(rec.id, 'rejected')}>
              Rejeitar
            </Button>
            <Button size="small" variant={rec.status === 'skipped' ? 'contained' : 'outlined'} color="warning"
              startIcon={<BlockIcon />} disabled={busy || rec.status === 'skipped'}
              onClick={() => onDecide(rec.id, 'skipped')}>
              Não vou usar
            </Button>
          </>
        )}
      </Stack>
    </ListItem>
  )
}

function DayPanel({ date, weekStart, isToday }) {
  const queryClient = useQueryClient()
  const day = useQuery({ queryKey: ['day', date], queryFn: () => api.day(date) })

  const afterChange = () => {
    queryClient.invalidateQueries({ queryKey: ['weekRecommendations', weekStart] })
    queryClient.invalidateQueries({ queryKey: ['dashboard'] })
  }
  const refresh = useMutation({
    mutationFn: () => api.refreshDay(date),
    onSuccess: (data) => {
      queryClient.setQueryData(['day', date], data)
      afterChange()
    },
  })
  const answer = useMutation({
    mutationFn: (accept) => api.answerSuggestion(date, accept),
    onSuccess: (data) => {
      refresh.reset()
      queryClient.setQueryData(['day', date], data)
      afterChange()
    },
  })
  if (day.error) return <ErrorAlert error={day.error} onRetry={day.refetch} />
  if (!day.data) return <Loading />
  const { is_past: isPast, hourly, recommendations, summary, solar_source: source, suggestion, forecast_made_at: madeAt } = day.data

  return (
    <>
      <Section
        title={`${weekday(date)}, ${longDate(date)}`}
        action={
          isPast ? (
            <Chip label="Dia passado" />
          ) : (
            <Button variant="contained" startIcon={<AutorenewIcon />} loading={refresh.isPending}
              onClick={() => refresh.mutate()}>
              Atualizar previsão
            </Button>
          )
        }
      >
        <ErrorAlert error={refresh.error || answer.error} />
        {suggestion && (
          <Alert severity="info" sx={{ mb: 2 }}
            action={
              <Stack direction="row" spacing={1}>
                <Button size="small" variant="contained" disabled={answer.isPending} onClick={() => answer.mutate(true)}>Mudar</Button>
                <Button size="small" disabled={answer.isPending} onClick={() => answer.mutate(false)}>Manter</Button>
              </Stack>
            }>
            <AlertTitle>A previsão mudou: há horas melhores (mais {kwh(suggestion.gain_kwh)} de sol)</AlertTitle>
            {suggestion.changes.map((c) => (
              <div key={c.id}>
                {c.appliance}: {hourLabel(c.new.start_hour)}–{hourLabel(c.new.end_hour)} (antes {hourLabel(c.start_hour)}–{hourLabel(c.end_hour)})
              </div>
            ))}
          </Alert>
        )}
        {refresh.isSuccess && !suggestion && (
          <Alert severity="success" sx={{ mb: 2 }}>
            {isToday
              ? 'Para hoje não há previsão nova: é feita de véspera.'
              : 'Previsão atualizada: a recomendação continua igual.'}
          </Alert>
        )}
        <DayChart hourly={hourly} recommendations={recommendations}
          consumedLabel={isPast ? 'Consumo deste dia' : 'Consumo previsto'} />
        <Typography variant="caption" color="text.secondary" display="block">
          {SOURCE[source] ?? 'Sem previsão solar para este dia.'}
          {madeAt && ` Última atualização: ${new Date(madeAt).toLocaleString('pt-PT',
            { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}.`}
        </Typography>
      </Section>

      <Box sx={{ display: 'grid', gap: 2, mb: 3, gridTemplateColumns: { xs: '1fr 1fr', md: 'repeat(4, 1fr)' } }}>
        <StatCard label="Energia do sol" value={kwh(summary.from_sun_kwh)}
          hint={<>
            de {kwh(summary.consumed_kwh)} consumidos
            {summary.from_sun_share != null && (
              <><br />{percent(summary.from_sun_share)} da produção dos painéis
                <br />sem recomendações: {kwh(summary.usual_from_sun_kwh)} ({percent(summary.usual_from_sun_share)})</>
            )}
          </>} />
        <StatCard label="Energia da rede" value={kwh(summary.from_grid_kwh)} />
        <StatCard label="Poupança com o sol"
          value={summary.saved_eur == null ? '—' : eur(summary.saved_eur)}
          hint={summary.saved_eur == null && <>Define o tarifário no <Link component={RouterLink} to="/perfil">Perfil</Link></>} />
        <StatCard label="Ganho com as recomendações" value={kwh(summary.gain_kwh)}
          hint={summary.gain_eur == null ? 'mais sol aproveitado' : `${eur(summary.gain_eur)} a mais`} />
      </Box>
    </>
  )
}

function WeekRecommendations({ days, recommendations, weekStart }) {
  const queryClient = useQueryClient()
  const decide = useMutation({
    mutationFn: ({ id, decision }) => api.decide(id, decision),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['weekRecommendations', weekStart] })
      queryClient.invalidateQueries({ queryKey: ['day'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
  })
  const grouped = days.map((date) => ({
    date,
    items: recommendations.filter((rec) => rec.date === date),
  })).filter((group) => group.items.length > 0)

  return (
    <Section title="Recomendações da semana">
      <ErrorAlert error={decide.error} />
      {grouped.length === 0 ? (
        <Typography color="text.secondary">Sem recomendações para esta semana. Escolhe máquinas e dias em <Link component={RouterLink} to="/previsoes">Previsões</Link>.</Typography>
      ) : grouped.map(({ date, items }) => (
        <Box key={date} sx={{ mb: 2 }}>
          <Typography variant="subtitle2" sx={{ mb: 0.5 }}>{weekday(date)}, {longDate(date)}</Typography>
          <List disablePadding>
            {items.map((rec, index) => (
              <Box key={rec.id}>
                {index > 0 && <Divider />}
                <RecommendationItem
                  rec={rec}
                  busy={decide.isPending}
                  onDecide={(id, decision) => decide.mutate({ id, decision })}
                />
              </Box>
            ))}
          </List>
        </Box>
      ))}
      {grouped.length > 0 && <Typography variant="caption" color="text.secondary">Aceitar: corre à hora recomendada. Rejeitar: corre à tua hora habitual. Não vou usar: não corre. Depois de a hora passar, a decisão fica fechada.</Typography>}
    </Section>
  )
}

export default function WeekDecisionsPage() {
  const [params, setParams] = useSearchParams()
  const week = useQuery({ queryKey: ['week'], queryFn: api.currentWeek })
  const current = week.data?.week_start
  // ?semana= shows an earlier week (its Monday); the current one otherwise.
  const asked = params.get('semana')
  const weekStart = current && asked && asked < current ? asked : current
  const recs = useQuery({
    queryKey: ['weekRecommendations', weekStart],
    queryFn: () => api.weekRecommendations(weekStart),
    enabled: Boolean(weekStart),
  })

  if (week.error) return <ErrorAlert error={week.error} onRetry={week.refetch} />
  if (!week.data) return <Loading />

  const { today } = week.data
  const days = Array.from({ length: 7 }, (_, i) => addDays(weekStart, i))
  const goToWeek = (start) => setParams(start === current ? {} : { semana: start })
  const requested = params.get('dia')
  const selected = days.includes(requested) ? requested : days.includes(today) ? today : days[0]
  const pendingOn = (d) => (recs.data ?? []).filter((r) => r.date === d && r.status === 'pending').length

  return (
    <>
      <PageHeader
        title={weekTitle({ week_start: days[0], week_end: days[6] })}
        action={
          <Stack direction="row" spacing={1} alignItems="center">
            <IconButton aria-label="Semana anterior" onClick={() => goToWeek(addDays(weekStart, -7))}>
              <ChevronLeftIcon />
            </IconButton>
            <IconButton aria-label="Semana seguinte" disabled={weekStart === current}
              onClick={() => goToWeek(addDays(weekStart, 7))}>
              <ChevronRightIcon />
            </IconButton>
            {weekStart === current && (
              <Button variant="outlined" component={RouterLink} to={`/previsoes?dia=${encodeURIComponent(selected)}`}>Alterar máquinas e dias</Button>
            )}
          </Stack>
        }
      />
      <Tabs
        value={selected}
        onChange={(_, value) => setParams(weekStart === current ? { dia: value } : { semana: weekStart, dia: value })}
        variant="scrollable"
        allowScrollButtonsMobile
        sx={{ mb: 2 }}
      >
        {days.map((d) => (
          <Tab
            key={d}
            value={d}
            label={
              <Badge color="secondary" variant="dot" invisible={pendingOn(d) === 0}>
                <Stack alignItems="center" sx={{ px: 0.5 }}>
                  <span>{weekday(d)}{d === today ? ' (hoje)' : ''}</span>
                  <Typography variant="caption">{shortDate(d)}</Typography>
                </Stack>
              </Badge>
            }
          />
        ))}
      </Tabs>
      <DayPanel key={selected} date={selected} weekStart={weekStart} isToday={selected === today} />
      {recs.data && <WeekRecommendations days={days} recommendations={recs.data} weekStart={weekStart} />}
    </>
  )
}
