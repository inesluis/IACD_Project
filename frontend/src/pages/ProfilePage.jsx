import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Box, Button, InputAdornment, Stack, TextField, Typography } from '@mui/material'
import { api } from '../api/client.js'
import { useAuth, useMe } from '../auth/AuthContext.jsx'
import { ErrorAlert, Loading, PageHeader, Section } from '../components/common.jsx'

function TariffForm({ current }) {
  const queryClient = useQueryClient()
  const [value, setValue] = useState(current == null ? '' : String(current))
  const parsed = Number(value.replace(',', '.'))
  const invalid = value !== '' && !(parsed > 0 && parsed < 5)

  const save = useMutation({
    mutationFn: () => api.updateMe({ tariff_eur_kwh: value === '' ? null : parsed }),
    onSuccess: (user) => {
      queryClient.setQueryData(['me'], user)
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
  })

  return (
    <Stack
      component="form"
      spacing={2}
      onSubmit={(e) => {
        e.preventDefault()
        if (!invalid) save.mutate()
      }}
    >
      <Typography color="text.secondary">
        O preço que pagas por cada kWh, como vem na fatura. Serve para calcular quanto poupas.
      </Typography>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'flex-start' }}>
        <TextField
          label="Tarifário"
          value={value}
          onChange={(e) => {
            setValue(e.target.value)
            save.reset()
          }}
          error={invalid}
          helperText={invalid ? 'Um número entre 0 e 5, ex.: 0,16' : ' '}
          slotProps={{ input: { endAdornment: <InputAdornment position="end">€/kWh</InputAdornment> }, htmlInput: { inputMode: 'decimal' } }}
        />
        <Button type="submit" variant="contained" loading={save.isPending} disabled={invalid} sx={{ mt: { sm: 1 } }}>
          Guardar
        </Button>
      </Stack>
      {save.isSuccess && <Alert severity="success">Tarifário guardado.</Alert>}
      <ErrorAlert error={save.error} />
    </Stack>
  )
}

function Field({ label, value }) {
  return (
    <Box>
      <Typography variant="body2" color="text.secondary">{label}</Typography>
      <Typography>{value}</Typography>
    </Box>
  )
}

function azimuthLabel(azimuth) {
  if (azimuth === 0) return '0° (virado a sul)'
  return `${azimuth}° (${azimuth < 0 ? 'para este' : 'para oeste'})`
}

export default function ProfilePage() {
  const me = useMe()
  const { signOut } = useAuth()

  return (
    <>
      <PageHeader title="Perfil" action={<Button variant="outlined" onClick={signOut}>Sair</Button>} />
      <ErrorAlert error={me.error} onRetry={me.refetch} />
      {me.isPending && <Loading />}
      {me.data && (
        <>
          <Section title="Conta">
            <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' } }}>
              <Field label="Nome" value={me.data.name} />
              <Field label="Utilizador" value={me.data.username} />
            </Box>
          </Section>
          <Section title="Tarifário de eletricidade">
            <TariffForm current={me.data.tariff_eur_kwh} />
          </Section>
          <Section title="Instalação solar">
            {me.data.installation ? (
              <>
                <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr 1fr', sm: 'repeat(3, 1fr)' } }}>
                  <Field label="Latitude" value={me.data.installation.latitude} />
                  <Field label="Longitude" value={me.data.installation.longitude} />
                  <Field label="Potência" value={`${me.data.installation.kwp} kWp`} />
                  <Field label="Inclinação" value={`${me.data.installation.tilt}°`} />
                  <Field label="Orientação" value={azimuthLabel(me.data.installation.azimuth)} />
                </Box>
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 2 }}>
                  Por agora a instalação é fixa e não se pode alterar.
                </Typography>
              </>
            ) : (
              <Typography color="text.secondary">
                Esta conta ainda não tem uma instalação solar registada, por isso ainda não há previsões.
              </Typography>
            )}
          </Section>
        </>
      )}
    </>
  )
}
