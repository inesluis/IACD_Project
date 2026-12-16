import { Link as RouterLink } from 'react-router-dom'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Chip, Divider, List, ListItem, ListItemText, MenuItem, Stack, TextField, Typography } from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import EditOutlinedIcon from '@mui/icons-material/EditOutlined'
import SaveOutlinedIcon from '@mui/icons-material/SaveOutlined'
import CloseIcon from '@mui/icons-material/Close'
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline'
import { api } from '../api/client.js'
import { ErrorAlert, Loading, PageHeader, Section } from '../components/common.jsx'
import { kwh } from '../utils/format.js'

export function applianceDetails(a) {
  const parts = [a.type_label]
  if (a.energy_class) parts.push(`classe ${a.energy_class}`)
  if (a.energy_kwh_cycle != null) parts.push(`${kwh(a.energy_kwh_cycle)} por ciclo`)
  if (a.programme_minutes != null) parts.push(`${Math.round(a.programme_minutes / 60 * 10) / 10} h`)
  if (a.uses_per_week) parts.push(`${a.uses_per_week}x por semana`)
  return parts.join(' · ')
}

function ApplianceRow({ appliance }) {
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(appliance.name || `${appliance.brand} ${appliance.model_identifier}`)
  const [uses, setUses] = useState(appliance.uses_per_week ?? '')
  const rename = useMutation({
    mutationFn: () => api.renameAppliance(appliance.id, name, appliance.schedulable ? uses || null : null),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['appliances'] })
      setEditing(false)
    },
  })

  const remove = useMutation({
    mutationFn: () => api.removeAppliance(appliance.id),
    onSuccess: () => queryClient.invalidateQueries(),
  })
  const confirmRemove = () => {
    if (window.confirm(`Remover “${appliance.name}”? Deixa de aparecer nas previsões. Os dias que já passaram mantêm-se.`)) remove.mutate()
  }
  const error = rename.error || remove.error

  return (
    <>
      <ListItem
        secondaryAction={(
          <Stack direction="row" spacing={1} alignItems="center">
            {appliance.schedulable && <Chip size="small" color="primary" variant="outlined" label="Programável" />}
            {editing ? (
              <>
                <Button size="small" startIcon={<SaveOutlinedIcon />} disabled={!name.trim() || rename.isPending}
                  loading={rename.isPending} onClick={() => rename.mutate()}>Guardar</Button>
                <Button size="small" startIcon={<CloseIcon />} disabled={rename.isPending}
                  onClick={() => { setName(appliance.name || `${appliance.brand} ${appliance.model_identifier}`); setUses(appliance.uses_per_week ?? ''); setEditing(false) }}>Cancelar</Button>
              </>
            ) : (
              <>
              <Button size="small" startIcon={<EditOutlinedIcon />} onClick={() => setEditing(true)}>Editar</Button>
                <Button size="small" color="error" startIcon={<DeleteOutlineIcon />} loading={remove.isPending}
                  onClick={confirmRemove}>Remover</Button>
              </>
            )}
          </Stack>
        )}
        sx={{ pr: editing ? 28 : 36 }}
      >
        {editing ? (
          <Stack direction="row" spacing={1}>
          <TextField fullWidth size="small" label="Nome da máquina" value={name}
            slotProps={{ htmlInput: { maxLength: 80 } }}
            onChange={(event) => setName(event.target.value)} onKeyDown={(event) => {
              if (event.key === 'Enter' && name.trim() && !rename.isPending) rename.mutate()
              if (event.key === 'Escape') setEditing(false)
            }} />
          {appliance.schedulable && (
            <TextField select size="small" label="Vezes por semana" value={uses} sx={{ minWidth: 170 }}
              onChange={(event) => setUses(event.target.value)}>
              <MenuItem value="">Sem limite</MenuItem>
              {[1, 2, 3, 4, 5, 6, 7].map((n) => <MenuItem key={n} value={n}>{n}</MenuItem>)}
            </TextField>
          )}
          </Stack>
        ) : (
          <ListItemText primary={appliance.name || `${appliance.brand} ${appliance.model_identifier}`} secondary={applianceDetails(appliance)} />
        )}
      </ListItem>
      {error && <Typography color="error" variant="body2" sx={{ px: 2, pb: 1 }}>{error.message}</Typography>}
    </>
  )
}

export default function AppliancesPage() {
  const appliances = useQuery({ queryKey: ['appliances'], queryFn: api.myAppliances })

  return (
    <>
      <PageHeader
        title="As minhas máquinas"
        action={
          <Button variant="contained" startIcon={<AddIcon />} component={RouterLink} to="/maquinas/nova">
            Nova
          </Button>
        }
      />
      <ErrorAlert error={appliances.error} onRetry={appliances.refetch} />
      {appliances.isPending && <Loading />}
      {appliances.data && (
        <Section>
          {appliances.data.length === 0 ? (
            <Typography color="text.secondary">
              Ainda não tens máquinas. Carrega em “Nova” para procurar a tua no catálogo.
            </Typography>
          ) : (
            <List disablePadding>
              {appliances.data.map((a, i) => (
                <Stack key={a.id}>
                  {i > 0 && <Divider component="li" />}
                  <ApplianceRow appliance={a} />
                </Stack>
              ))}
            </List>
          )}
        </Section>
      )}
    </>
  )
}
