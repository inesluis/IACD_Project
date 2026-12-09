import { useState } from 'react'
import { Link as RouterLink, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import { Alert, Button, Link, Stack, TextField, Typography } from '@mui/material'
import { api } from '../api/client.js'
import { useAuth } from '../auth/AuthContext.jsx'
import AuthShell from '../components/AuthShell.jsx'

export default function LoginPage() {
  const { token, signIn } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')

  const login = useMutation({
    mutationFn: () => api.login(username, password),
    onSuccess: (session) => {
      signIn(session)
      navigate(location.state?.from ?? '/', { replace: true })
    },
  })

  if (token) return <Navigate to="/" replace />

  return (
    <AuthShell title="Entrar">
      <Stack
        component="form"
        spacing={2}
        onSubmit={(e) => {
          e.preventDefault()
          login.mutate()
        }}
      >
        <TextField label="Utilizador" value={username} onChange={(e) => setUsername(e.target.value)}
          autoComplete="username" required autoFocus />
        <TextField label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password" required />
        {login.error && <Alert severity="error">{login.error.message}</Alert>}
        <Button type="submit" variant="contained" size="large" loading={login.isPending}>
          Entrar
        </Button>
        <Typography variant="body2">
          Não tens conta? <Link component={RouterLink} to="/registo">Regista-te</Link>
        </Typography>
        <Typography variant="caption" color="text.secondary">
          Conta de demonstração: <b>demo</b> / <b>demo</b>
        </Typography>
      </Stack>
    </AuthShell>
  )
}
