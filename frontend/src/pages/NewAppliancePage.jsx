import { useState } from 'react'
import { Link as RouterLink, useNavigate, useSearchParams } from 'react-router-dom'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Button, Divider, InputAdornment, LinearProgress, List, ListItem, ListItemText, Stack,
  TextField, ToggleButton, ToggleButtonGroup, Typography,
} from '@mui/material'
import SearchIcon from '@mui/icons-material/Search'
import { api } from '../api/client.js'
import { ErrorAlert, PageHeader, Section } from '../components/common.jsx'
import useDebounced from '../utils/useDebounced.js'
import { applianceDetails } from './AppliancesPage.jsx'

const TYPES = [
  ['', 'Todas'], ['maq_lavar', 'Lavar roupa'], ['maq_loica', 'Lavar loiça'], ['maq_secar', 'Secar roupa'],
]
const PAGE = 10

// Search the catalogue, or browse one type, and add a model.
export default function NewAppliancePage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const returnDay = params.get('dia')
  const queryClient = useQueryClient()
  const [text, setText] = useState('')
  const [names, setNames] = useState({})
  const [type, setType] = useState('')
  const [limit, setLimit] = useState(PAGE)
  const q = useDebounced(text.trim())
  const searching = type !== '' || q.length >= 2

  const results = useQuery({
    queryKey: ['search', q, type, limit],
    queryFn: () => api.searchAppliances(q, type, limit),
    enabled: searching,
    placeholderData: keepPreviousData,
  })

  const add = useMutation({
    mutationFn: ({ registrationNumber, name }) => api.addAppliance(registrationNumber, name),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['appliances'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
      navigate(returnDay ? `/previsoes?dia=${encodeURIComponent(returnDay)}` : '/maquinas')
    },
  })

  return (
    <>
      <PageHeader title="Nova máquina" subtitle="Procura pela marca e pelo modelo, como aparecem na etiqueta." />
      <Section>
        <TextField
          fullWidth
          autoFocus
          placeholder="Marca, modelo (ex.: Bosch SMS4)"
          value={text}
          onChange={(e) => { setText(e.target.value); setLimit(PAGE) }}
          slotProps={{ input: { startAdornment: <InputAdornment position="start"><SearchIcon /></InputAdornment> } }}
        />
        <ToggleButtonGroup exclusive size="small" color="primary" value={type} sx={{ mt: 1.5, flexWrap: 'wrap' }}
          aria-label="Tipo de máquina"
          onChange={(_, value) => { if (value !== null) { setType(value); setLimit(PAGE) } }}>
          {TYPES.map(([value, label]) => <ToggleButton key={value} value={value}>{label}</ToggleButton>)}
        </ToggleButtonGroup>
        {results.isFetching && <LinearProgress sx={{ mt: 1 }} />}
        <ErrorAlert error={results.error || add.error} />

        <Typography variant="overline" color="text.secondary" sx={{ display: 'block', mt: 2 }}>
          Correspondências semelhantes
        </Typography>
        {!searching && <Typography color="text.secondary">Escreve pelo menos 2 letras ou escolhe um tipo.</Typography>}
        {searching && results.data?.length === 0 && (
          <Typography color="text.secondary">Nenhum modelo encontrado. Experimenta só a marca.</Typography>
        )}
        {searching && results.data?.length > 0 && (
          <List disablePadding>
            {results.data.map((m, i) => (
              <Stack key={m.registration_number}>
                {i > 0 && <Divider component="li" />}
                <ListItem
                  secondaryAction={
                    <Button
                      variant="outlined"
                      size="small"
                      loading={add.isPending && add.variables?.registrationNumber === m.registration_number}
                      disabled={add.isPending}
                      // No name typed: null, and the app shows the brand and model.
                      onClick={() => add.mutate({ registrationNumber: m.registration_number, name: names[m.registration_number]?.trim() || null })}
                    >
                      Adicionar
                    </Button>
                  }
                  sx={{ pr: 14 }}
                >
                  <Stack spacing={0.5} sx={{ flex: 1, mr: 2 }}>
                    <ListItemText primary={`${m.brand} ${m.model_identifier}`} secondary={applianceDetails(m)} />
                    <TextField
                      size="small"
                      label="Nome da máquina"
                      placeholder={`${m.brand} ${m.model_identifier}`}
                      value={names[m.registration_number] ?? ''}
                      slotProps={{ htmlInput: { maxLength: 80 } }}
                      onChange={(event) => setNames({ ...names, [m.registration_number]: event.target.value })}
                    />
                  </Stack>
                </ListItem>
              </Stack>
            ))}
          </List>
        )}
        {searching && results.data?.length === limit && limit < 500 && (
          <Button fullWidth sx={{ mt: 1 }} loading={results.isFetching} onClick={() => setLimit(limit + PAGE)}>
            Mostrar mais
          </Button>
        )}
      </Section>
      <Button component={RouterLink} to={returnDay ? `/previsoes?dia=${encodeURIComponent(returnDay)}` : '/maquinas'}>Voltar</Button>
    </>
  )
}
