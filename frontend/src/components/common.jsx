import { Alert, Box, Button, CircularProgress, Paper, Stack, Typography } from '@mui/material'

export function PageHeader({ title, subtitle, action }) {
  return (
    <Stack
      direction={{ xs: 'column', sm: 'row' }}
      justifyContent="space-between"
      alignItems={{ xs: 'stretch', sm: 'flex-start' }}
      spacing={2}
      sx={{ mb: 3 }}
    >
      <Box>
        <Typography variant="h5" component="h1">{title}</Typography>
        {subtitle && <Typography color="text.secondary">{subtitle}</Typography>}
      </Box>
      {action}
    </Stack>
  )
}

export function Loading() {
  return (
    <Box sx={{ display: 'grid', placeItems: 'center', py: 6 }}>
      <CircularProgress />
    </Box>
  )
}

export function ErrorAlert({ error, onRetry }) {
  if (!error) return null
  return (
    <Alert
      severity="error"
      sx={{ my: 2 }}
      action={onRetry && <Button color="inherit" size="small" onClick={() => onRetry()}>Tentar de novo</Button>}
    >
      {error.message}
    </Alert>
  )
}

export function Section({ title, action, children }) {
  return (
    <Paper sx={{ p: { xs: 2, md: 3 }, mb: 3 }}>
      {(title || action) && (
        <Stack direction="row" justifyContent="space-between" alignItems="center" spacing={2} sx={{ mb: 2 }}>
          <Typography variant="h6" component="h2">{title}</Typography>
          {action}
        </Stack>
      )}
      {children}
    </Paper>
  )
}

export function StatCard({ label, value, hint }) {
  return (
    <Paper sx={{ p: 2 }}>
      <Typography variant="body2" color="text.secondary">{label}</Typography>
      <Typography variant="h5" component="p" sx={{ mt: 0.5 }}>{value}</Typography>
      {hint && <Typography variant="caption" color="text.secondary">{hint}</Typography>}
    </Paper>
  )
}

/** The credit Open-Meteo's licence asks for next to its data. */
export function WeatherCredit() {
  return (
    <Typography variant="caption" color="text.secondary" component="p">
      <a href="https://open-meteo.com/" target="_blank" rel="noreferrer" style={{ color: 'inherit' }}>
        Weather data by Open-Meteo.com
      </a>
    </Typography>
  )
}
