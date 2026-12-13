import { createTheme } from '@mui/material'

// The interface is purple; in the charts each thing has its own colour:
// sun = yellow, consumption = blue, accepted = green, usual load = grey.
export const colors = {
  solar: '#eda100',
  solarFill: '#fbe3a6',
  consumption: '#2a78d6',
  baseline: '#6b6b6b',
  consumed: '#2a78d6',
  scheduled: '#008300',
  regular: '#2a78d6',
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
