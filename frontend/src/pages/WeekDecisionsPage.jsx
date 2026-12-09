import { Link as RouterLink, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Avatar, Badge, Box, Button, Chip, Divider, Link, List, ListItem, ListItemAvatar, ListItemText,
  Stack, Tab, Tabs, Typography,
} from '@mui/material'
import AutorenewIcon from '@mui/icons-material/Autorenew'
import CheckIcon from '@mui/icons-material/Check'
import CloseIcon from '@mui/icons-material/Close'
import { api } from '../api/client.js'
import DayChart from '../components/DayChart.jsx'
import { ErrorAlert, Loading, PageHeader, Section } from '../components/common.jsx'
import { hourLabel, kwh, longDate, percent, shortDate, weekday } from '../utils/format.js'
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
  const decide = useMutation({
    mutationFn: ({ id, decision }) => api.decide(id, decision),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['day', date] })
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

      <Section title="Recomendações">
        <ErrorAlert error={decide.error} />
        {recommendations.length === 0 ? (
          <Typography color="text.secondary">
            Sem recomendações para este dia.{' '}
            {!isPast && <>Escolhe máquinas e dias em <Link component={RouterLink} to="/previsoes">Previsões</Link>.</>}
          </Typography>
        ) : (
          <List disablePadding>
            {recommendations.map((rec, i) => (
              <Box key={rec.id}>
                {i > 0 && <Divider />}
                <RecommendationItem
                  rec={rec}
                  canDecide={!isPast}
                  busy={decide.isPending}
                  onDecide={(id, decision) => decide.mutate({ id, decision })}
                />
              </Box>
            ))}
          </List>
        )}
        {!isPast && recommendations.length > 0 && (
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
            As horas são fixas: aceita as que te dão jeito e rejeita as outras.
          </Typography>
        )}
      </Section>
    </>
  )
}

export default function WeekDecisionsPage() {
  const [params, setParams] = useSearchParams()
  const week = useQuery({ queryKey: ['week'], queryFn: api.currentWeek })
  const weekStart = week.data?.week_start
  const recs = useQuery({
    queryKey: ['weekRecommendations', weekStart],
    queryFn: () => api.weekRecommendations(weekStart),
    enabled: Boolean(weekStart),
  })

  if (week.error) return <ErrorAlert error={week.error} onRetry={week.refetch} />
  if (!week.data) return <Loading />

  const { days, today } = week.data
  const requested = params.get('dia')
  const selected = days.includes(requested) ? requested : days.includes(today) ? today : days[0]
  const pendingOn = (d) => (recs.data ?? []).filter((r) => r.date === d && r.status === 'pending').length

  return (
    <>
      <PageHeader
        title={weekTitle(week.data)}
        action={<Button variant="outlined" component={RouterLink} to="/previsoes">Alterar máquinas e dias</Button>}
      />
      <Tabs
        value={selected}
        onChange={(_, value) => setParams({ dia: value })}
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
    </>
  )
}
