import { useState } from 'react'
import { Link as RouterLink, Navigate, useNavigate } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import { Alert, Button, Link, Stack, TextField, Typography } from '@mui/material'
import { api } from '../api/client.js'
import { useAuth } from '../auth/AuthContext.jsx'
import AuthShell from '../components/AuthShell.jsx'

export default function SignupPage() {
  const { token, signIn } = useAuth()
  const navigate = useNavigate()
  const [form, setForm] = useState({ name: '', username: '', password: '', confirm: '' })
  const set = (field) => (e) => setForm({ ...form, [field]: e.target.value })
  const mismatch = form.confirm !== '' && form.confirm !== form.password

  const signup = useMutation({
    mutationFn: () => api.signup({ name: form.name, username: form.username, password: form.password }),
    onSuccess: (session) => {
      signIn(session)
      navigate('/', { replace: true })
    },
  })

  if (token) return <Navigate to="/" replace />

  return (
    <AuthShell title="Criar conta">
      <Stack
        component="form"
        spacing={2}
        onSubmit={(e) => {
          e.preventDefault()
          if (!mismatch) signup.mutate()
        }}
      >
        <TextField label="Nome" value={form.name} onChange={set('name')} autoComplete="name" required autoFocus />
        <TextField label="Utilizador" value={form.username} onChange={set('username')} autoComplete="username"
          required helperText="Pelo menos 3 caracteres" />
        <TextField label="Password" type="password" value={form.password} onChange={set('password')}
          autoComplete="new-password" required helperText="Pelo menos 4 caracteres" />
        <TextField label="Repetir password" type="password" value={form.confirm} onChange={set('confirm')}
          autoComplete="new-password" required error={mismatch}
          helperText={mismatch ? 'As passwords não são iguais' : ' '} />
        {signup.error && <Alert severity="error">{signup.error.message}</Alert>}
        <Button type="submit" variant="contained" size="large" loading={signup.isPending}>
          Criar conta
        </Button>
        <Typography variant="body2">
          Já tens conta? <Link component={RouterLink} to="/login">Entra</Link>
        </Typography>
      </Stack>
    </AuthShell>
  )
}
