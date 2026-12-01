import ErrorEstado from '../components/ErrorEstado';
import React, { useState, useEffect, useMemo } from 'react';
import { useNavigate, useLocation, useParams, useSearchParams, Link } from 'react-router-dom';
import { IconoBuscar, IconoCerrar, IconoSinImagen, IconoSubir } from '../components/Iconos';
import { useMediciones } from '../hooks/useMediciones';
import { useMedicionesPunto } from '../hooks/useMedicionesPunto';
import { useBloques } from '../hooks/useBloques';
import { useEmpresas } from '../hooks/useEmpresas';
import { useUsuarioPerfil } from '../hooks/useUsuario';
import { useAuth } from '../auth/AuthContext';
import { normalizar } from '../lib/textUtils';
import { formatFecha } from '../utils/dateFormat';
import {
  SIN_ASIGNAR,
  claveEmpresa,
  clavePunto,
  carpetasDeEmpresas,
  carpetasDePuntos,
  iniciales,
  bloquesDeEmpresa,
  formatearConteoMediciones,
} from '../lib/galeriaCarpetas';
import GaleriaBreadcrumb from '../components/GaleriaBreadcrumb';
import GaleriaCarpetas from '../components/GaleriaCarpetas';
import GaleriaFotos from '../components/GaleriaFotos';
import Skeleton, { SkeletonLinea, SkeletonCaja } from '../components/Skeleton';
import { CARD_TITULO_STYLE, CARD_SUBTITULO_STYLE, CARD_PILDORA_STYLE } from '../components/cardTextStyles';
import { useConteoRecordado } from '../hooks/useConteoRecordado';

// The folder summary and search use the 1000 most recent measurements (backend max,
// no masks or detections). A point's photos are requested separately from
// /mediciones/{id_punto} so they are not truncated.
const LIMITE_MEDICIONES = 1000;

// Ghost-card grid with the same geometry and typography as CarpetaCard / MedicionCard:
// each text bar sits in an element with the real text style so line height matches.
// `conNivel`: point cards have a level row (zone cards do not).
function GaleriaSkeleton({ cantidad, fotos = false, conNivel = false }) {
  const filaNivel = (
    <div style={{
      display: 'flex', alignItems: 'center', gap: 6, marginTop: 4,
      fontSize: 13, fontWeight: 600, flexWrap: 'wrap', lineHeight: fotos ? undefined : 1.25,
    }}>
      <Skeleton width={20} height={20} radius="50%" />
      <span><SkeletonLinea width={70} /></span>
    </div>
  );
  return (
    <div
      aria-busy="true"
      style={{
        display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))',
        gap: 'var(--space-4)',
      }}
    >
      {Array.from({ length: cantidad }, (_, i) => (
        <div
          key={i}
          style={{
            display: 'flex', flexDirection: 'column', gap: 10, padding: 14,
            background: 'var(--bg-card)', border: '1px solid var(--border)',
            borderRadius: 14, overflow: 'hidden', boxShadow: 'var(--shadow-sm)',
          }}
        >
          <div>
            <div style={CARD_TITULO_STYLE}><SkeletonLinea width="65%" /></div>
            <div style={CARD_SUBTITULO_STYLE}><SkeletonLinea width="40%" /></div>
          </div>
          <Skeleton height={fotos ? 164 : 140} radius={10} />
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, marginTop: 2 }}>
            {fotos ? (
              <div>
                <div style={{
                  fontFamily: 'var(--font-ui)', fontWeight: 800, fontSize: 18,
                  lineHeight: 1.05, letterSpacing: '-0.02em',
                }}>
                  <SkeletonLinea width={48} />
                </div>
                <div style={{ fontSize: 11, marginTop: 2, fontFamily: 'var(--font-ui)' }}>
                  <SkeletonLinea width={70} />
                </div>
                {filaNivel}
              </div>
            ) : (
              <div style={{ minWidth: 0 }}>
                <div style={{ fontSize: 12, fontFamily: 'var(--font-ui)', fontWeight: 600 }}>
                  <SkeletonLinea width={60} />
                </div>
                {conNivel && filaNivel}
              </div>
            )}
            <SkeletonCaja width={fotos ? 56 : 30} style={CARD_PILDORA_STYLE} />
          </div>
        </div>
      ))}
    </div>
  );
}

function EstadoVacio({ icono: Icono, titulo, texto, children }) {
  return (
    <div style={{
      display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
      gap: 'var(--space-4)', padding: '60px 20px',
      background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: 12,
    }}>
      <div style={{
        width: 60, height: 60, borderRadius: 14,
        background: 'var(--bg-inset)', border: '1px solid var(--border)',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
      }}>
        <Icono size={26} aria-hidden="true" style={{ color: 'var(--text-faint)' }} />
      </div>
      <div style={{ textAlign: 'center' }}>
        <div style={{ fontFamily: 'var(--font-ui)', fontWeight: 600, fontSize: 16, color: 'var(--text-primary)', marginBottom: 6 }}>
          {titulo}
        </div>
        <div style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', marginBottom: children ? 'var(--space-4)' : 0 }}>
          {texto}
        </div>
        {children}
      </div>
    </div>
  );
}

const botonAmbarStyle = {
  display: 'inline-flex', alignItems: 'center', gap: 7,
  padding: '10px 18px', background: 'var(--accent-amber)',
  border: 'none', borderRadius: 8, cursor: 'pointer', textDecoration: 'none',
  fontFamily: 'var(--font-ui)', fontWeight: 600, fontSize: 'var(--text-sm)', color: 'white',
};

// Server-side cap of GET /mediciones/{punto}?limite= (LIMITE_PUNTO_MAX).
const LIMITE_FOTOS_PUNTO = 500;

// ─── Gallery page ───
// Three levels, each with its own route (browser Back works):
//   /galeria                              companies (super_admin with several) or points
//   /galeria/zona/:empresaId              a company's points
//   /galeria/zona/:empresaId/:bloqueId    a point's photos
// With an active search (?q=) every level shows all matching photos.
// (/galeria/:idMedicion remains the measurement detail.)
export default function GaleriaPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { empresaId, bloqueId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();

  const { mediciones, loading, error, refetch } = useMediciones(LIMITE_MEDICIONES, { resumen: true });
  // Photos without a point ("_sin") have no id to query: they come from the summary.
  const idPuntoApi = bloqueId && bloqueId !== SIN_ASIGNAR ? bloqueId : null;
  const { mediciones: medicionesPunto, loading: cargandoPunto, error: errorPunto, refetch: refetchPunto } =
    useMedicionesPunto(idPuntoApi, { completo: true });
  const { bloques, loading: cargandoBloques } = useBloques(true);
  const { user } = useAuth();
  const esSuperAdmin = user?.groups?.includes('super_admin');
  // /upload is for super_admin, admin and tecnico only (RoleRoute): cliente does not see the link.
  const puedeSubir = ['super_admin', 'admin', 'tecnico'].some(r => user?.groups?.includes(r));
  const { empresas } = useEmpresas(esSuperAdmin);
  const { perfil } = useUsuarioPerfil();

  // ─── Search ───
  // Lives in the URL (?q=) so Back from a detail keeps the results.
  const q = searchParams.get('q') ?? '';
  const [texto, setTexto] = useState(q);
  useEffect(() => { setTexto(q); }, [q]);
  useEffect(() => {
    if (texto === q) return undefined;
    const t = setTimeout(() => setSearchParams(texto ? { q: texto } : {}, { replace: true }), 350);
    return () => clearTimeout(t);
  }, [texto, q, setSearchParams]);
  const consulta = normalizar(q);

  // ─── Names ───
  // The measurement only carries empresa_id: super_admin resolves against the company
  // list; everyone else only sees their own company (from the profile).
  const nombreEmpresa = (id) => {
    if (id === SIN_ASIGNAR) return 'Sin zona';
    const nombre = esSuperAdmin
      ? empresas.find(e => e.id_empresa === id)?.nombre
      : perfil?.empresa_nombre;
    return nombre ?? 'Zona';
  };
  // Company logo (short-lived presigned URL): super_admin takes it from the company
  // list; others from their own affiliation in the profile.
  const logoEmpresa = (id) => {
    if (id === SIN_ASIGNAR) return null;
    return (esSuperAdmin
      ? empresas.find(e => e.id_empresa === id)?.logo_url
      : (perfil?.empresa_id === id ? perfil?.empresa_logo_url : null)) ?? null;
  };
  const ciudadDe = (id) => bloques.find(b => b.id_bloque === id)?.ciudad ?? null;
  const portadaPunto = (id) => bloques.find(b => b.id_bloque === id)?.portada_url ?? null;
  const nombrePunto = (m) => m.bloque_nombre ?? 'Sin punto asignado';

  // ─── Folders ───
  const carpetasEmpresa = useMemo(() => carpetasDeEmpresas(mediciones), [mediciones]);
  // Only a super_admin with data from several companies needs that level.
  const variasEmpresas = esSuperAdmin && (carpetasEmpresa.length > 1 || empresas.length > 1);
  const empresaActual = empresaId ?? carpetasEmpresa[0]?.id ?? perfil?.empresa_id ?? bloques[0]?.empresa_id;
  const deEmpresa = useMemo(
    () => mediciones.filter(m => claveEmpresa(m) === empresaActual),
    [mediciones, empresaActual],
  );
  const carpetasPunto = useMemo(
    () => carpetasDePuntos(deEmpresa, bloquesDeEmpresa(bloques, empresaActual)),
    [deEmpresa, bloques, empresaActual],
  );
  const fotosDelPunto = useMemo(() => (idPuntoApi ? medicionesPunto
    : bloqueId ? deEmpresa.filter(m => clavePunto(m) === bloqueId) : []),
  [idPuntoApi, medicionesPunto, bloqueId, deEmpresa]);

  const nivelVista = consulta ? 'busqueda'
    : bloqueId ? 'fotos'
    : (empresaId || !variasEmpresas) ? 'puntos'
    : 'empresas';

  const volverA = `${location.pathname}${location.search}`;
  const rutaEmpresa = `/galeria/zona/${empresaActual}`;
  const bloqueActualObj = bloques.find(b => b.id_bloque === bloqueId);
  const tituloPunto = fotosDelPunto[0]
    ? nombrePunto(fotosDelPunto[0])
    : (bloqueActualObj?.nombre ?? 'Punto');

  // Breadcrumbs: the company only appears if that level exists for this user.
  const tramos = [{ label: 'Galería', to: '/galeria' }];
  if (nivelVista === 'busqueda') {
    tramos.push({ label: 'Resultados de la búsqueda' });
  } else {
    if (variasEmpresas && nivelVista !== 'empresas') tramos.push({ label: nombreEmpresa(empresaActual), to: rutaEmpresa });
    if (nivelVista === 'fotos') tramos.push({ label: tituloPunto });
  }

  const resultados = useMemo(() => (nivelVista === 'busqueda'
    ? mediciones.filter(m => normalizar(`${m.nombre ?? ''} ${m.notas ?? ''}`).includes(consulta))
    : []), [nivelVista, mediciones, consulta]);

  let titulo = 'Galería de mediciones';
  let subtitulo = '';
  if (nivelVista === 'busqueda') {
    titulo = 'Resultados de la búsqueda';
    subtitulo = formatearConteoMediciones(resultados);
  } else if (nivelVista === 'empresas') {
    subtitulo = `${carpetasEmpresa.length} ${carpetasEmpresa.length === 1 ? 'zona' : 'zonas'} · ${formatearConteoMediciones(mediciones)}`;
  } else if (nivelVista === 'puntos') {
    if (variasEmpresas) titulo = nombreEmpresa(empresaActual);
    subtitulo = `${carpetasPunto.length} ${carpetasPunto.length === 1 ? 'punto' : 'puntos'} · ${formatearConteoMediciones(deEmpresa)}`;
  } else {
    titulo = tituloPunto;
    const ciudadTxt = ciudadDe(bloqueId);
    const conteoTxt = formatearConteoMediciones(fotosDelPunto);
    subtitulo = ciudadTxt ? `${ciudadTxt} · ${conteoTxt}` : conteoTxt;
  }

  const [toolbarRight, setToolbarRight] = useState(null);
  const [seleccionando, setSeleccionando] = useState(false);

  // ─── Content ───
  const itemsEmpresa = carpetasEmpresa.map(c => ({
    key: c.id,
    to: `/galeria/zona/${c.id}`,
    titulo: nombreEmpresa(c.id),
    subtitulo: `${c.puntos} ${c.puntos === 1 ? 'punto' : 'puntos'} · ${c.etiquetaConteo || formatearConteoMediciones(c.mediciones)}`,
    logo: logoEmpresa(c.id),
    iniciales: iniciales(nombreEmpresa(c.id)),
    detalle: `Última medición ${formatFecha(c.ultima.timestamp)}`,
  }));
  const itemsPunto = carpetasPunto.map(c => {
    const tituloCarpeta = c.nombre || (c.ultima ? nombrePunto(c.ultima) : 'Punto');
    return {
      key: c.id,
      to: `/galeria/zona/${empresaActual}/${c.id}`,
      titulo: tituloCarpeta,
      subtitulo: ciudadDe(c.id) ?? c.subtitulo ?? 'Sin ciudad',
      portada: portadaPunto(c.id) ?? c.preview,
      iniciales: iniciales(tituloCarpeta),
      detalle: c.etiquetaConteo || formatearConteoMediciones(c.mediciones),
      nivel: c.ultima ? (c.ultima.nivel_corrosion ?? 0) : null,
    };
  });

  // On a point's page, that point's load wins over the summary's.
  const enPunto = nivelVista === 'fotos' && idPuntoApi;
  const cargando = enPunto ? cargandoPunto && medicionesPunto.length === 0 : loading && mediciones.length === 0;
  const fallo = enPunto ? errorPunto : error;
  const sinDatos = enPunto ? medicionesPunto.length === 0 : mediciones.length === 0;

  // Ghost card count: what this same view had last time.
  const itemsConteo = nivelVista === 'busqueda' ? resultados
    : nivelVista === 'fotos' ? fotosDelPunto
    : nivelVista === 'empresas' ? itemsEmpresa : itemsPunto;
  const claveConteo = consulta ? 'galeria:busqueda'
    : bloqueId ? `galeria:fotos:${bloqueId}`
    : `galeria:${empresaId ?? 'raiz'}`;
  const cantidadSkeleton = useConteoRecordado(claveConteo, itemsConteo, cargando);

  let contenido;
  if (cargando) {
    contenido = <GaleriaSkeleton
      cantidad={cantidadSkeleton}
      fotos={!!bloqueId && !consulta}
      conNivel={!!empresaId || !esSuperAdmin}
    />;
  } else if (fallo && sinDatos) {
    contenido = <ErrorEstado titulo="No se pudieron cargar las mediciones." detalle={fallo} onRetry={enPunto ? refetchPunto : refetch} />;
  } else if (!enPunto && !cargandoBloques && (
    (mediciones.length === 0 && carpetasPunto.length === 0)
    // Super admin with no photos: the companies level would be empty (points or companies exist, but no photo).
    || (nivelVista === 'empresas' && itemsEmpresa.length === 0)
  )) {
    contenido = (
      <EstadoVacio
        icono={IconoSinImagen} titulo="Sin mediciones todavía"
        texto={puedeSubir ? 'Sube tu primera imagen para comenzar el monitoreo de corrosión.' : 'Aún no hay mediciones registradas en tu zona.'}
      >
        {puedeSubir && (
          <button onClick={() => navigate('/upload')} style={botonAmbarStyle}>
            <IconoSubir size={15} aria-hidden="true" />
            Subir primera medición
          </button>
        )}
      </EstadoVacio>
    );
  } else if (nivelVista === 'busqueda') {
    contenido = resultados.length === 0 ? (
      <EstadoVacio icono={IconoBuscar} titulo="Sin resultados" texto="Ninguna foto coincide con la búsqueda por nombre o notas." />
    ) : (
      <GaleriaFotos
        mediciones={resultados}
        volverA={volverA}
        contexto={m => (variasEmpresas ? `${nombreEmpresa(claveEmpresa(m))} · ` : '') + nombrePunto(m)}
        toolbarTarget={toolbarRight}
        onSeleccionChange={setSeleccionando}
      />
    );
  } else if (nivelVista === 'empresas') {
    contenido = <GaleriaCarpetas items={itemsEmpresa} />;
  } else if (nivelVista === 'puntos') {
    contenido = itemsPunto.length === 0 ? (
      <EstadoVacio icono={IconoSinImagen} titulo="Esta carpeta no tiene fotos" texto="No hay mediciones en esta zona.">
        <Link to="/galeria" style={botonAmbarStyle}>Volver a la galería</Link>
      </EstadoVacio>
    ) : <GaleriaCarpetas items={itemsPunto} />;
  } else {
    contenido = fotosDelPunto.length === 0 ? (
      <EstadoVacio icono={IconoSinImagen} titulo="Este punto aún no tiene fotos" texto="Sube la primera medición para iniciar el historial de este punto.">
        <div style={{ display: 'flex', gap: 'var(--space-2-5)', justifyContent: 'center', flexWrap: 'wrap' }}>
          {puedeSubir && (
            <button type="button" onClick={() => navigate('/upload')} style={botonAmbarStyle}>
              <IconoSubir size={15} aria-hidden="true" />
              Nueva medición
            </button>
          )}
          <Link
            to={variasEmpresas ? rutaEmpresa : '/galeria'}
            style={{
              ...botonAmbarStyle,
              background: 'var(--bg-inset)',
              border: '1px solid var(--border)',
              color: 'var(--text-secondary)',
            }}
          >
            Volver
          </Link>
        </div>
      </EstadoVacio>
    ) : (
      <>
        {idPuntoApi && fotosDelPunto.length >= LIMITE_FOTOS_PUNTO && (
          <div role="note" style={{
            marginBottom: 12, padding: '8px 12px', background: 'var(--bg-inset)',
            border: '1px solid var(--border)', borderRadius: 8,
            fontFamily: 'var(--font-ui)', fontSize: 'var(--text-xs)', color: 'var(--text-secondary)',
          }}>
            Se muestran las {LIMITE_FOTOS_PUNTO} fotos más recientes de este punto. Las anteriores y los conteos de cada lote pueden estar incompletos.
          </div>
        )}
        <GaleriaFotos
          mediciones={fotosDelPunto}
          volverA={volverA}
          puntoActual={idPuntoApi}
          listaIncompleta={!!idPuntoApi && fotosDelPunto.length >= LIMITE_FOTOS_PUNTO}
          toolbarTarget={toolbarRight}
          onSeleccionChange={setSeleccionando}
        />
      </>
    );
  }

  return (
    <div style={{ padding: '12px 20px 80px' }}>
      <GaleriaBreadcrumb tramos={tramos} />

      {/* ── Title + compact one-line subtitle ── */}
      <div style={{
        display: 'flex', alignItems: 'baseline', flexWrap: 'wrap',
        columnGap: 10, rowGap: 2, marginBottom: 8,
      }}>
        <h2 style={{
          fontFamily: 'var(--font-ui)', fontWeight: 700, fontSize: 'var(--text-lg)',
          color: 'var(--text-primary)', margin: 0, lineHeight: 1.2,
        }}>
          {titulo}
        </h2>
        {!cargando && subtitulo && (
          <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', fontFamily: 'var(--font-ui)', lineHeight: 1.2 }}>
            {subtitulo}
          </span>
        )}
      </div>

      {/* ── Single bar: search on the left + count/order/select on the right ── */}
      <div style={{
        display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        flexWrap: 'wrap', gap: 8, marginBottom: 10,
      }}>
        <div style={{ position: 'relative', flex: '1 1 220px', maxWidth: 320 }}>
          <IconoBuscar
            size={13}
            aria-hidden="true"
            style={{
              position: 'absolute', left: 10, top: '50%', transform: 'translateY(-50%)',
              color: 'var(--text-faint)', pointerEvents: 'none',
            }}
          />
          <input
            id="filtro-notas"
            name="buscar-nombre-notas"
            type="search"
            spellCheck={false}
            aria-label="Buscar fotos por nombre o notas"
            placeholder="Buscar por nombre o notas…"
            value={texto}
            onChange={e => setTexto(e.target.value)}
            style={{
              width: '100%', height: 32, boxSizing: 'border-box',
              padding: '0 28px 0 30px', background: 'var(--bg-card-solid)',
              border: '1px solid var(--border-strong)', borderRadius: 7,
              fontSize: 'var(--text-xs)', color: 'var(--text-primary)',
              fontFamily: 'var(--font-ui)', outline: 'none',
            }}
          />
          {texto && (
            <button
              type="button"
              onClick={() => setTexto('')}
              title="Borrar búsqueda"
              aria-label="Borrar búsqueda"
              style={{
                position: 'absolute', right: 8, top: '50%', transform: 'translateY(-50%)',
                background: 'none', border: 'none', padding: 0, cursor: 'pointer',
                display: 'flex', color: 'var(--text-faint)',
              }}
            >
              <IconoCerrar size={12} />
            </button>
          )}
        </div>
        <div ref={setToolbarRight} style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginLeft: 'auto' }} />
      </div>

      {contenido}

      {puedeSubir && !seleccionando && (
        <button
          type="button"
          onClick={() => navigate('/upload')}
          className="galeria-fab"
          aria-label="Nueva medición"
          title="Nueva medición"
        >
          <IconoSubir size={16} aria-hidden="true" />
          <span className="galeria-fab-label">Nueva medición</span>
        </button>
      )}
    </div>
  );
}
