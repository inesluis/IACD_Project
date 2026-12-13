import { Link as RouterLink, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Avatar, Badge, Box, Button, Chip, Divider, IconButton, Link, List, ListItem, ListItemAvatar,
  ListItemText, Stack, Tab, Tabs, Typography,
} from '@mui/material'
import AutorenewIcon from '@mui/icons-material/Autorenew'
import CheckIcon from '@mui/icons-material/Check'
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import CloseIcon from '@mui/icons-material/Close'
import { api } from '../api/client.js'
import DayChart from '../components/DayChart.jsx'
import { ErrorAlert, Loading, PageHeader, Section } from '../components/common.jsx'
import { addDays, hourLabel, kwh, longDate, percent, shortDate, weekday } from '../utils/format.js'
import { weekTitle } from './WeekSelectionPage.jsx'

const STATUS = {
  pending: { label: 'Por decidir', color: 'default' },
  accepted: { label: 'Aceite', color: 'success' },
  rejected: { label: 'Rejeitada', color: 'error' },
}

function RecommendationItem({ rec, canDecide, onDecide, busy }) {
  const status = STATUS[rec.status]
  return (
    <ListItem
      sx={{ flexWrap: 'wrap', gap: 1, px: 0 }}
    >
      <ListItemAvatar>
        <Avatar sx={{ bgcolor: rec.status === 'rejected' ? 'grey.400' : 'primary.main' }}>{rec.letter}</Avatar>
      </ListItemAvatar>
      <ListItemText
        sx={{ flex: '1 1 240px' }}
        primary={`${rec.appliance} · ${hourLabel(rec.start_hour)}–${hourLabel(rec.end_hour)}`}
        secondary={`${rec.type_label} · ${kwh(rec.energy_kwh)} · ${percent(rec.solar_share)} com energia solar`}
      />
      <Stack direction="row" spacing={1} alignItems="center">
        <Chip size="small" label={status.label} color={status.color} variant={rec.status === 'pending' ? 'outlined' : 'filled'} />
        {canDecide && (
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
          </>
        )}
      </Stack>
    </ListItem>
  )
}

function DayPanel({ date, weekStart }) {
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
  if (day.error) return <ErrorAlert error={day.error} onRetry={day.refetch} />
  if (!day.data) return <Loading />
  const { is_past: isPast, hourly, recommendations } = day.data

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
        <ErrorAlert error={refresh.error} />
        <DayChart hourly={hourly} recommendations={recommendations} showConsumed={isPast} />
      </Section>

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
                  canDecide  // past days too: the consumption is simulated
                  busy={decide.isPending}
                  onDecide={(id, decision) => decide.mutate({ id, decision })}
                />
              </Box>
            ))}
          </List>
        </Box>
      ))}
      {grouped.length > 0 && <Typography variant="caption" color="text.secondary">As horas são fixas: aceita as que te dão jeito e rejeita as outras.</Typography>}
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
      <DayPanel key={selected} date={selected} weekStart={weekStart} />
      {recs.data && <WeekRecommendations days={days} recommendations={recs.data} weekStart={weekStart} />}
    </>
  )
}
