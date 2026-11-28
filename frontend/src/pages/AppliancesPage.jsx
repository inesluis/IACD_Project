import { Link as RouterLink } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Button, Chip, Divider, List, ListItem, ListItemText, Stack, Typography } from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import { api } from '../api/client.js'
import { ErrorAlert, Loading, PageHeader, Section } from '../components/common.jsx'
import { kwh } from '../utils/format.js'

export function applianceDetails(a) {
  const parts = [a.type_label]
  if (a.energy_class) parts.push(`classe ${a.energy_class}`)
  if (a.energy_kwh_cycle != null) parts.push(`${kwh(a.energy_kwh_cycle)} por ciclo`)
  if (a.programme_minutes != null) parts.push(`${Math.round(a.programme_minutes / 60 * 10) / 10} h`)
  return parts.join(' · ')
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
                  <ListItem
                    secondaryAction={a.schedulable && <Chip size="small" color="primary" variant="outlined" label="Programável" />}
                  >
                    <ListItemText primary={`${a.brand} ${a.model_identifier}`} secondary={applianceDetails(a)} />
                  </ListItem>
                </Stack>
              ))}
            </List>
          )}
        </Section>
      )}
    </>
  )
}
