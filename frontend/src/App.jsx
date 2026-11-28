import { Navigate, Route, Routes } from 'react-router-dom'
import { RequireAuth } from './auth/AuthContext.jsx'
import Layout from './components/Layout.jsx'
import LoginPage from './pages/LoginPage.jsx'
import SignupPage from './pages/SignupPage.jsx'
import HomePage from './pages/HomePage.jsx'
import AppliancesPage from './pages/AppliancesPage.jsx'
import NewAppliancePage from './pages/NewAppliancePage.jsx'
import WeekSelectionPage from './pages/WeekSelectionPage.jsx'
import WeekDecisionsPage from './pages/WeekDecisionsPage.jsx'
import HistoryPage from './pages/HistoryPage.jsx'
import ProfilePage from './pages/ProfilePage.jsx'

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/registo" element={<SignupPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<HomePage />} />
        <Route path="maquinas" element={<AppliancesPage />} />
        <Route path="maquinas/nova" element={<NewAppliancePage />} />
        <Route path="previsoes" element={<WeekSelectionPage />} />
        <Route path="previsoes/decisoes" element={<WeekDecisionsPage />} />
        <Route path="historico" element={<HistoryPage />} />
        <Route path="perfil" element={<ProfilePage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
