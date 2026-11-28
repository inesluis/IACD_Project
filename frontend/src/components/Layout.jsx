import { useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import {
  AppBar, Box, Divider, Drawer, IconButton, List, ListItemButton, ListItemIcon,
  ListItemText, Toolbar, Typography, useMediaQuery, useTheme,
} from '@mui/material'
import MenuIcon from '@mui/icons-material/Menu'
import HomeOutlinedIcon from '@mui/icons-material/HomeOutlined'
import LocalLaundryServiceOutlinedIcon from '@mui/icons-material/LocalLaundryServiceOutlined'
import AutorenewIcon from '@mui/icons-material/Autorenew'
import CalendarMonthOutlinedIcon from '@mui/icons-material/CalendarMonthOutlined'
import AccountCircleOutlinedIcon from '@mui/icons-material/AccountCircleOutlined'
import LogoutIcon from '@mui/icons-material/Logout'
import WbSunnyOutlinedIcon from '@mui/icons-material/WbSunnyOutlined'
import { useAuth } from '../auth/AuthContext.jsx'

const DRAWER_WIDTH = 220

const NAV = [
  { to: '/', label: 'Início', icon: <HomeOutlinedIcon />, end: true },
  { to: '/maquinas', label: 'Máquinas', icon: <LocalLaundryServiceOutlinedIcon /> },
  { to: '/previsoes', label: 'Previsões', icon: <AutorenewIcon /> },
  { to: '/historico', label: 'Histórico', icon: <CalendarMonthOutlinedIcon /> },
  { to: '/perfil', label: 'Perfil', icon: <AccountCircleOutlinedIcon /> },
]

function Brand() {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, color: 'primary.main' }}>
      <WbSunnyOutlinedIcon />
      <Typography variant="h6" component="span">SolarCast</Typography>
    </Box>
  )
}

function Menu({ onNavigate }) {
  const { signOut } = useAuth()
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <Toolbar><Brand /></Toolbar>
      <Divider />
      <List sx={{ flexGrow: 1 }}>
        {NAV.map((item) => (
          <ListItemButton
            key={item.to}
            component={NavLink}
            to={item.to}
            end={item.end}
            onClick={onNavigate}
            sx={{
              mx: 1, borderRadius: 2,
              '&.active': { bgcolor: 'primary.main', color: 'primary.contrastText' },
              '&.active .MuiListItemIcon-root': { color: 'primary.contrastText' },
            }}
          >
            <ListItemIcon sx={{ minWidth: 40 }}>{item.icon}</ListItemIcon>
            <ListItemText primary={item.label} />
          </ListItemButton>
        ))}
      </List>
      <Divider />
      <List>
        <ListItemButton onClick={signOut} sx={{ mx: 1, borderRadius: 2 }}>
          <ListItemIcon sx={{ minWidth: 40 }}><LogoutIcon /></ListItemIcon>
          <ListItemText primary="Sair" />
        </ListItemButton>
      </List>
    </Box>
  )
}

// Side menu on large screens; on phones it hides behind a button.
export default function Layout() {
  const theme = useTheme()
  const isDesktop = useMediaQuery(theme.breakpoints.up('md'))
  const [open, setOpen] = useState(false)

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh' }}>
      {!isDesktop && (
        <AppBar position="fixed" color="inherit" elevation={0} sx={{ borderBottom: 1, borderColor: 'divider' }}>
          <Toolbar>
            <IconButton edge="start" onClick={() => setOpen(true)} aria-label="Abrir menu" sx={{ mr: 1 }}>
              <MenuIcon />
            </IconButton>
            <Brand />
          </Toolbar>
        </AppBar>
      )}
      <Drawer
        variant={isDesktop ? 'permanent' : 'temporary'}
        open={isDesktop || open}
        onClose={() => setOpen(false)}
        sx={{ width: DRAWER_WIDTH, flexShrink: 0, '& .MuiDrawer-paper': { width: DRAWER_WIDTH } }}
      >
        <Menu onNavigate={() => setOpen(false)} />
      </Drawer>
      <Box component="main" sx={{ flexGrow: 1, minWidth: 0, p: { xs: 2, md: 4 } }}>
        {!isDesktop && <Toolbar />}
        <Box sx={{ maxWidth: 1100, mx: 'auto' }}>
          <Outlet />
        </Box>
      </Box>
    </Box>
  )
}
