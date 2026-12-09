import { createTheme } from '@mui/material'

// Purple, as in the screen designs (design/).
export const colors = {
  solar: '#9575cd',
  solarFill: '#d1c4e9',
  consumption: '#4527a0',
  baseline: '#311b92',
  consumed: '#b39ddb',
  scheduled: '#7e57c2',
  regular: '#d1c4e9',
}

const theme = createTheme({
  palette: {
    primary: { main: '#5e35b1' },
    secondary: { main: '#9575cd' },
    background: { default: '#f7f5fb', paper: '#ffffff' },
  },
  shape: { borderRadius: 12 },
  typography: {
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
    h4: { fontWeight: 700 },
    h5: { fontWeight: 700 },
    h6: { fontWeight: 600 },
  },
  components: {
    MuiButton: { defaultProps: { disableElevation: true }, styleOverrides: { root: { textTransform: 'none' } } },
    MuiToggleButton: { styleOverrides: { root: { textTransform: 'none' } } },
    MuiTab: { styleOverrides: { root: { textTransform: 'none' } } },
    MuiPaper: { defaultProps: { variant: 'outlined' } },
  },
})

export default theme
