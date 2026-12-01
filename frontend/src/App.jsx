import React, { Suspense, lazy, useEffect, useState } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth, obtenerRutaInicial } from './auth/AuthContext';
import { RefreshKeyProvider } from './hooks/RefreshKeyContext';
import { UploadManagerProvider } from './hooks/UploadManagerContext';
import ProtectedRoute from './auth/ProtectedRoute';
import RoleRoute from './auth/RoleRoute';
import AppLayout from './layouts/AppLayout';
import RouteFallback from './components/RouteFallback';
import LimiteErrores from './components/LimiteErrores';

function HomeRedirect() {
  const { user } = useAuth();
  const [destino] = useState(() => obtenerRutaInicial(user, false, false));
  useEffect(() => {
    obtenerRutaInicial(user, false, true);
  }, [user]);
  return <Navigate to={destino} replace />;
}

// LoginPage is imported normally: it is the first screen without a session, so deferring it only adds a hop.
import LoginPage from './pages/LoginPage';

// The rest uses React.lazy: each page downloads when visited, instead of shipping the
// map, charts and EXIF reader to someone who only opens their profile.
const DashboardPage       = lazy(() => import('./pages/DashboardPage'));
const UploadPage          = lazy(() => import('./pages/UploadPage'));
const GaleriaPage         = lazy(() => import('./pages/GaleriaPage'));
const MedicionDetailPage  = lazy(() => import('./pages/MedicionDetailPage'));
const BloquesPage         = lazy(() => import('./pages/BloquesPage'));
const ZonasPage           = lazy(() => import('./pages/ZonasPage'));
const UsersPage           = lazy(() => import('./pages/UsersPage'));
const ConfiguracionPage   = lazy(() => import('./pages/ConfiguracionPage'));
const NotFoundPage        = lazy(() => import('./pages/NotFoundPage'));
const PrivacidadPage      = lazy(() => import('./pages/PrivacidadPage'));
const QuePixelRustPage    = lazy(() => import('./pages/QuePixelRustPage'));


export default function App() {
  return (
    <LimiteErrores pantallaCompleta>
    <BrowserRouter>
      <AuthProvider>
        <RefreshKeyProvider>
          <UploadManagerProvider>
            <Suspense fallback={<RouteFallback />}>
              <Routes>
              {/* Public route */}
              <Route path="/login" element={<LoginPage />} />

              {/* Authenticated routes inside the sidebar layout */}
              <Route
                element={
                  <ProtectedRoute>
                    <AppLayout />
                  </ProtectedRoute>
                }
              >
                <Route path="/"                    element={<HomeRedirect />} />
                <Route path="/que-es-pixelrust"    element={<QuePixelRustPage />} />
                <Route path="/dashboard"           element={<DashboardPage />} />
                {/* Gallery by folders: company -> point -> photos. Prefixed with "zona" so it does not clash with /galeria/:idMedicion (the detail). */}
                <Route path="/galeria"             element={<GaleriaPage />} />
                <Route path="/galeria/zona/:empresaId" element={<GaleriaPage />} />
                <Route path="/galeria/zona/:empresaId/:bloqueId" element={<GaleriaPage />} />
                <Route path="/galeria/:idMedicion" element={<MedicionDetailPage />} />
                {/* "Mi perfil" was merged into Configuración; this redirect keeps old /perfil links working. */}
                <Route path="/perfil"              element={<Navigate to="/configuracion" replace />} />
                <Route path="/privacidad"          element={<PrivacidadPage />} />

                <Route path="/upload" element={
                  <RoleRoute roles={['super_admin', 'admin', 'tecnico']}><UploadPage /></RoleRoute>
                } />
                {/* Monitoring points: super_admin/admin/tecnico can enter and CREATE
                    (the backend opens POST /bloques to all three); edit/disable/delete
                    stay admin/super_admin only (BloquesPage hides them for tecnico).
                    cliente cannot enter. */}
                <Route path="/puntos" element={
                  <RoleRoute roles={['super_admin', 'admin', 'tecnico']}><BloquesPage /></RoleRoute>
                } />
                {/* Zones (= companies/affiliations): department/city/material and the
                    area drawn on the map. Separate from Puntos, super_admin only
                    (same backend rule as GET/POST/PUT /empresas). */}
                <Route path="/zonas" element={
                  <RoleRoute roles={['super_admin']}><ZonasPage /></RoleRoute>
                } />
                {/* tecnico enters to create a cliente (see CREATABLE_ROLES) even though
                    GET /usuarios answers 403 for the list */}
                <Route path="/usuarios" element={
                  <RoleRoute roles={['super_admin', 'admin', 'tecnico']}><UsersPage /></RoleRoute>
                } />
                {/* Own account settings: all roles (demo sees a read-only note) */}
                <Route path="/configuracion" element={
                  <RoleRoute roles={['super_admin', 'admin', 'tecnico', 'cliente', 'demo']}><ConfiguracionPage /></RoleRoute>
                } />

                {/* An unknown route shows a 404 inside the layout, with the sidebar
                    available. Without a session, ProtectedRoute sends to /login first. */}
                <Route path="*" element={<NotFoundPage />} />
              </Route>
            </Routes>
          </Suspense>
        </UploadManagerProvider>
      </RefreshKeyProvider>
    </AuthProvider>
    </BrowserRouter>
    </LimiteErrores>
  );
}
