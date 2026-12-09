import { Box, Paper, Stack, Typography } from '@mui/material'
import WbSunnyOutlinedIcon from '@mui/icons-material/WbSunnyOutlined'
import HouseOutlinedIcon from '@mui/icons-material/HouseOutlined'

// The two-panel card of the login and sign-up screens: form on the left,
// SolarCast on the right (stacked on phones).
export default function AuthShell({ title, children }) {
  return (
    <Box sx={{ minHeight: '100vh', display: 'grid', placeItems: 'center', p: 2 }}>
      <Paper
        sx={{
          width: '100%', maxWidth: 820, overflow: 'hidden', borderWidth: 2, borderColor: 'primary.dark',
          display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' },
        }}
      >
        <Box sx={{ p: { xs: 3, sm: 5 }, order: { xs: 2, sm: 1 } }}>
          <Typography variant="h5" sx={{ mb: 3 }}>{title}</Typography>
          {children}
        </Box>
        <Stack
          alignItems="center"
          justifyContent="center"
          spacing={1}
          sx={{ p: 4, order: { xs: 1, sm: 2 }, bgcolor: 'primary.main', color: 'primary.contrastText' }}
        >
          <Stack direction="row" alignItems="flex-end" spacing={1}>
            <HouseOutlinedIcon sx={{ fontSize: 72 }} />
            <WbSunnyOutlinedIcon sx={{ fontSize: 44, mb: 5 }} />
          </Stack>
          <Typography variant="h4" component="p">SolarCast</Typography>
          <Typography variant="body2" sx={{ opacity: 0.85, textAlign: 'center' }}>
            Usa a energia dos teus painéis na hora certa.
          </Typography>
        </Stack>
      </Paper>
    </Box>
  )
}
