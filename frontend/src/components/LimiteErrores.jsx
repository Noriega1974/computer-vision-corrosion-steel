import React from 'react';
import { Link } from 'react-router-dom';
import { esErrorDeCarga } from '../lib/erroresCarga';

// Catches render errors inside a page so one broken screen never blanks the whole app:
// the sidebar stays usable and the user gets a way to retry. AppLayout keys it by route,
// so navigating to another page clears the error.
// `pantallaCompleta` is the top-level variant around the whole app (sidebar, login and
// layout included): it fills the screen and only offers a reload, because the state that
// crashed may live above any retry.
export default class LimiteErrores extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
    this.reintentar = this.reintentar.bind(this);
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidUpdate(prevProps) {
    if (this.state.error && prevProps.pathname !== this.props.pathname) this.reintentar();
  }

  componentDidCatch(error, info) {
    console.error('Error al mostrar la página', error, info?.componentStack);
  }

  reintentar() {
    this.setState({ error: null });
  }

  recargar() {
    window.location.reload();
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const { pantallaCompleta } = this.props;
    // A failed chunk download means either a new deploy or a dropped connection; reloading fixes both.
    const errorDeCarga = esErrorDeCarga(error);
    const recargarEnLugarDeReintentar = errorDeCarga || pantallaCompleta;
    const tarjeta = (
      <div role="alert" style={{
        maxWidth: 520, margin: pantallaCompleta ? 0 : '48px auto', padding: '20px 22px', borderRadius: 12,
        background: 'var(--bg-card)', border: '1px solid var(--border)', color: 'var(--text-primary)',
        fontFamily: 'var(--font-ui)',
      }}>
        <h2 style={{ margin: '0 0 6px', fontSize: 'var(--text-lg)' }}>
          {errorDeCarga ? 'No se pudo cargar esta página' : 'No pudimos mostrar esta página'}
        </h2>
        <p style={{ margin: '0 0 14px', color: 'var(--text-secondary)', fontSize: 'var(--text-sm)' }}>
          {errorDeCarga
            ? 'Puede que hayamos publicado una versión nueva mientras la tenías abierta o que se haya cortado la conexión. Recarga la página para continuar; tus datos no se perdieron.'
            : 'Ocurrió un error inesperado. Tus datos no se perdieron. Intenta de nuevo o vuelve al inicio.'}
        </p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {recargarEnLugarDeReintentar ? (
            <button type="button" className="btn-accion btn-accion--ok" onClick={this.recargar}>Recargar</button>
          ) : (
            <button type="button" className="btn-accion btn-accion--ok" onClick={this.reintentar}>Reintentar</button>
          )}
          {pantallaCompleta ? (
            // Outside the router: a full page load is the only way out.
            <a href="/dashboard" className="btn-accion btn-accion--plain">Ir al inicio</a>
          ) : (
            // Inside the app: client-side navigation keeps in-memory state such as the upload queue.
            <Link to="/dashboard" className="btn-accion btn-accion--plain">Ir al inicio</Link>
          )}
        </div>
      </div>
    );
    if (!pantallaCompleta) return tarjeta;
    return (
      <div style={{
        minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: 16, boxSizing: 'border-box', background: 'var(--bg-page)',
      }}>
        {tarjeta}
      </div>
    );
  }
}
