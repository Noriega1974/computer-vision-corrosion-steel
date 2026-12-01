import { leerModoOscuro, CLAVE_MODO_OSCURO } from '../lib/tema';
import React, { useState, useEffect } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import Sidebar from '../components/Sidebar';
import PageHeader from '../components/PageHeader';
import LimiteErrores from '../components/LimiteErrores';
import { esCuentaDemo } from '../lib/roles';
import { almacen } from '../lib/almacenSeguro';

export default function AppLayout() {
  const { logout, user } = useAuth();
  const modoDemo = esCuentaDemo(user?.groups);
  const { pathname } = useLocation();

  // Sidebar state, persisted in localStorage
  const [collapsed, setCollapsed] = useState(
    () => almacen.leer('corria-sidebar-collapsed') === 'true'
  );

  // Dark mode, persisted in localStorage
  const [darkMode, setDarkMode] = useState(leerModoOscuro);

  // Mobile sidebar state (overlay)
  const [mobileOpen, setMobileOpen] = useState(false);

  // Detect mobile with a resize listener
  const [isMobile, setIsMobile] = useState(window.innerWidth < 768);

  useEffect(() => {
    const handler = () => setIsMobile(window.innerWidth < 768);
    window.addEventListener('resize', handler);
    return () => window.removeEventListener('resize', handler);
  }, []);

  // Apply the theme to the root document
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', darkMode ? 'dark' : 'light');
  }, [darkMode]);

  // Only an explicit toggle saves the choice; mounting never writes the key.
  const alternarOscuro = () => {
    const siguiente = !darkMode;
    almacen.guardar(CLAVE_MODO_OSCURO, siguiente);
    setDarkMode(siguiente);
    window.dispatchEvent(new CustomEvent('corria-darkmode', { detail: siguiente }));
  };

  // The "Modo de visualización" selector in Configuración changes the theme from
  // there; listen to the same event dispatched above.
  useEffect(() => {
    const handler = (e) => setDarkMode(e.detail);
    window.addEventListener('corria-darkmode', handler);
    return () => window.removeEventListener('corria-darkmode', handler);
  }, []);

  // Persist sidebar state
  useEffect(() => {
    almacen.guardar('corria-sidebar-collapsed', collapsed);
  }, [collapsed]);

  // Close the mobile sidebar when switching to desktop
  useEffect(() => {
    if (!isMobile) setMobileOpen(false);
  }, [isMobile]);

  function handleSidebarToggle() {
    if (isMobile) {
      setMobileOpen(o => !o);
    } else {
      setCollapsed(c => !c);
    }
  }

  // On mobile a collapsed sidebar means closed (overlay)
  const sidebarCollapsed = isMobile ? !mobileOpen : collapsed;

  return (
    <div style={{
      display: 'flex',
      height: '100vh',
      overflow: 'hidden',
      background: 'var(--bg-page)',
    }}>
      {/* Mobile backdrop */}
      {isMobile && mobileOpen && (
        <div
          onClick={() => setMobileOpen(false)}
          style={{
            position: 'fixed', inset: 0,
            background: 'rgba(0,0,0,0.45)',
            zIndex: 150,
          }}
        />
      )}

      {/* Sidebar */}
      <Sidebar
        collapsed={sidebarCollapsed}
        isMobile={isMobile}
        onToggle={handleSidebarToggle}
        onLogout={logout}
      />

      {/* Main area: header + content */}
      <div style={{
        flex: 1,
        display: 'flex',
        flexDirection: 'column',
        overflow: 'hidden',
        minWidth: 0,
      }}>
        <PageHeader
          onMenuToggle={handleSidebarToggle}
          isMobile={isMobile}
          darkMode={darkMode}
          onToggleDark={alternarOscuro}
        />

        {modoDemo && (
          <div role="status" style={{
            // Above the dashboard's fixed ambient background, which would otherwise cover it.
            position: 'relative',
            zIndex: 1,
            padding: '6px 16px',
            background: 'var(--bg-inset)',
            borderBottom: '1px solid var(--border)',
            color: 'var(--text-muted)',
            fontFamily: 'var(--font-data)',
            fontSize: 'var(--text-xs)',
            letterSpacing: '0.04em',
            textAlign: 'center',
          }}>
            Modo demostración: solo lectura. Datos de ejemplo de una corrida de laboratorio ya terminada (4 láminas, 17 días), por eso no hay mediciones recientes.
          </div>
        )}

        <main style={{
          flex: 1,
          overflow: 'auto',
          background: 'var(--bg-page)',
        }}>
          <LimiteErrores pathname={pathname}>
            <Outlet />
          </LimiteErrores>
        </main>
      </div>
    </div>
  );
}
