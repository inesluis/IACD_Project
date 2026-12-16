import { useState } from 'react'
import { Link as RouterLink, useNavigate, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Avatar, Box, Button, Link, Stack, ToggleButton, ToggleButtonGroup, Typography,
} from '@mui/material'
import AutorenewIcon from '@mui/icons-material/Autorenew'
import AddIcon from '@mui/icons-material/Add'
import { api } from '../api/client.js'
import { ErrorAlert, Loading, PageHeader, Section } from '../components/common.jsx'
import { shortDate, weekday } from '../utils/format.js'

export function weekTitle(week) {
  return `Previsão da semana de ${shortDate(week.week_start)} a ${shortDate(week.week_end)}`
}

// Letters follow the order of the machines that have at least one day,
// the same order the backend uses for the recommendations.
function lettersFor(appliances, days) {
  const chosen = appliances.filter((a) => days[a.id].length > 0)
  return Object.fromEntries(chosen.map((a, i) => [a.id, String.fromCharCode(65 + i)]))
}

function SelectionEditor({ week, appliances, initial, skipped }) {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const returnDay = week.days.includes(params.get('dia')) ? params.get('dia') : null
  const queryClient = useQueryClient()
  const isPast = (day) => day < week.today
  // Days already past stay marked (and locked); only the others are sent.
  const [days, setDays] = useState(() =>
    Object.fromEntries(appliances.map((a) => [
      a.id,
      initial.find((i) => i.user_appliance_id === a.id)?.days ?? [],
    ])),
  )
  const letters = lettersFor(appliances, days)
  // A day the machine was not used does not count towards the weekly limit.
  const uses = (id) => days[id].filter((d) => !skipped.has(`${id}:${d}`)).length
  const chosen = appliances.filter((a) => days[a.id].some((d) => !isPast(d)))

  const recommend = useMutation({
    mutationFn: async () => {
      await api.saveSelection(week.week_start,
        chosen.map((a) => ({ user_appliance_id: a.id, days: days[a.id].filter((d) => !isPast(d)) })))
      return api.makeRecommendations(week.week_start)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['selection'] })
      queryClient.invalidateQueries({ queryKey: ['weekRecommendations'] })
      queryClient.invalidateQueries({ queryKey: ['day'] })
      navigate(`/previsoes/decisoes${returnDay ? `?dia=${encodeURIComponent(returnDay)}` : ''}`)
    },
  })

  return (
    <>
      <PageHeader
        title={weekTitle(week)}
        subtitle="Escolhe em que dias queres usar cada máquina. O SolarCast sugere a melhor hora."
        action={
          <Stack direction="row" spacing={1}>
            <Button component={RouterLink} to={`/previsoes/decisoes${returnDay ? `?dia=${encodeURIComponent(returnDay)}` : ''}`}>Ver recomendações</Button>
            <Button
              variant="contained"
              startIcon={<AutorenewIcon />}
              loading={recommend.isPending}
              disabled={chosen.length === 0}
              onClick={() => recommend.mutate()}
            >
              Recomendação
            </Button>
          </Stack>
        }
      />
      <ErrorAlert error={recommend.error} />
      <Section>
        <Stack spacing={3}>
          {appliances.map((a) => (
            <Box key={a.id}>
              <Stack direction="row" spacing={1.5} alignItems="center" sx={{ mb: 1 }}>
                <Avatar sx={{ width: 32, height: 32, fontSize: 16, bgcolor: letters[a.id] ? 'primary.main' : 'grey.300' }}>
                  {letters[a.id] ?? '·'}
                </Avatar>
                <Box>
                  <Typography fontWeight={600}>{a.name || `${a.brand} ${a.model_identifier}`}</Typography>
                  <Typography variant="body2" color="text.secondary">
                    {a.type_label}
                    {a.uses_per_week && ` · ${uses(a.id)} de ${a.uses_per_week} vezes esta semana`}
                  </Typography>
                </Box>
              </Stack>
              <ToggleButtonGroup
                value={days[a.id]}
                onChange={(_, value) => setDays({ ...days, [a.id]: value.sort() })}
                color="primary"
                size="small"
                sx={{ flexWrap: 'wrap' }}
                aria-label={`Dias para ${a.name || `${a.brand} ${a.model_identifier}`}`}
              >
                {week.days.map((d) => (
                  <ToggleButton key={d} value={d}
                    disabled={isPast(d) || (!days[a.id].includes(d) && uses(a.id) >= (a.uses_per_week ?? 7))}
                    sx={{ flexDirection: 'column', px: 1.5, lineHeight: 1.2 }}>
                    <span>{weekday(d)}</span>
                    <Typography variant="caption" component="span">{shortDate(d)}</Typography>
                  </ToggleButton>
                ))}
              </ToggleButtonGroup>
            </Box>
          ))}
          <Link component={RouterLink} to={`/maquinas/nova${returnDay ? `?dia=${encodeURIComponent(returnDay)}` : ''}`} sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}>
            <AddIcon fontSize="small" /> outra máquina
          </Link>
        </Stack>
      </Section>
    </>
  )
}

export default function WeekSelectionPage() {
  const week = useQuery({ queryKey: ['week'], queryFn: api.currentWeek })
  const appliances = useQuery({ queryKey: ['appliances'], queryFn: api.myAppliances })
  const weekStart = week.data?.week_start
  const selection = useQuery({
    queryKey: ['selection', weekStart],
    queryFn: () => api.selection(weekStart),
    enabled: Boolean(weekStart),
  })

  const recs = useQuery({
    queryKey: ['weekRecommendations', weekStart],
    queryFn: () => api.weekRecommendations(weekStart),
    enabled: Boolean(weekStart),
  })

  const error = week.error || appliances.error || selection.error || recs.error
  if (error) return <ErrorAlert error={error} onRetry={() => { week.refetch(); appliances.refetch(); selection.refetch(); recs.refetch() }} />
  if (!week.data || !appliances.data || !selection.data || !recs.data) return <Loading />

  const schedulable = appliances.data.filter((a) => a.schedulable)
  if (schedulable.length === 0) {
    return (
      <>
        <PageHeader title={weekTitle(week.data)} />
        <Section>
          <Typography color="text.secondary" sx={{ mb: 2 }}>
            Ainda não tens máquinas que se possam programar (máquinas de lavar ou secar).
          </Typography>
          <Button variant="contained" component={RouterLink} to="/maquinas/nova">Adicionar máquina</Button>
        </Section>
      </>
    )
  }
  const skipped = new Set(recs.data.filter((r) => r.status === 'skipped').map((r) => `${r.user_appliance_id}:${r.date}`))
  return <SelectionEditor week={week.data} appliances={schedulable} initial={selection.data.items} skipped={skipped} />
}
