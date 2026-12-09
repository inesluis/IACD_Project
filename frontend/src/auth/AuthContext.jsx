import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, getToken, setToken, setUnauthorizedHandler } from '../api/client.js'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const queryClient = useQueryClient()
  const [token, setTokenState] = useState(getToken)

  const forget = useCallback(() => {
    setToken(null)
    setTokenState(null)
    queryClient.clear()
  }, [queryClient])

  useEffect(() => setUnauthorizedHandler(forget), [forget])

  const signIn = useCallback(
    ({ token: newToken, user }) => {
      setToken(newToken)
      setTokenState(newToken)
      queryClient.setQueryData(['me'], user)
    },
    [queryClient],
  )

  const signOut = useCallback(() => {
    api.logout().catch(() => {})
    forget()
  }, [forget])

  const value = useMemo(() => ({ token, signIn, signOut }), [token, signIn, signOut])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  return useContext(AuthContext)
}

// The logged-in user: name, tariff and installation.
export function useMe() {
  const { token } = useAuth()
  return useQuery({ queryKey: ['me'], queryFn: api.me, enabled: Boolean(token) })
}

// Sends anyone without a session to the login page, and back afterwards.
export function RequireAuth({ children }) {
  const { token } = useAuth()
  const location = useLocation()
  if (!token) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  return children
}
