import React, { useEffect } from 'react';
import { Link, useLocation } from 'react-router-dom';
import NivelIcon from '../components/NivelIcon';
import { IconoReproducir } from '../components/Iconos';
import { NIVELES, nivelColor } from '../lib/statusUtils';
import { formatoPct } from '../lib/textUtils';
import { VENTANA_DIAS } from '../lib/indicadoresSistema';
import {
  EJEMPLO_PCT_PLACA,
  EJEMPLO_PCT_FOTO,
  EJEMPLO_PCT_PLACA_EN_CUADRO,
  EJEMPLO_PCT_FONDO,
} from '../lib/ejemploGuia';

// App guide: what PixelRust is, why it exists, how to use it, how to read the result,
// what each account level allows and how accurate the model is. A reading page: one
// calm column, h2/h3 headings (PageHeader provides the h1) and semantic tables.
// Level ranges come from NIVELES (statusUtils), not copied by hand.

// Project video URL. While empty a placeholder is shown; paste an embed link
// (e.g. https://www.youtube.com/embed/ID) and the page renders the video.
const VIDEO_URL = 'https://www.youtube.com/embed/s2XlFHYBuXA';

const SECCIONES = [
  { id: 'por-que', titulo: 'Por qué existe' },
  { id: 'como-funciona', titulo: 'Cómo funciona' },
  { id: 'como-se-calcula', titulo: 'Cómo se calcula el %' },
  { id: 'guia', titulo: 'Guía rápida de uso' },
  { id: 'resultado', titulo: 'Cómo leer el resultado' },
  { id: 'cuentas', titulo: 'Niveles de cuenta' },
  { id: 'precision', titulo: 'Precisión del modelo' },
  { id: 'video', titulo: 'Video del proyecto' },
];

const DESCRIPCION_NIVEL = [
  'La lámina se ve sana; no hay corrosión apreciable.',
  'La corrosión ocupa una parte pequeña de la superficie.',
  'La corrosión cubre una parte importante de la superficie.',
  'La corrosión cubre una parte grande de la superficie; conviene programar una intervención.',
];

const ROLES = [
  {
    rol: 'Superadministrador',
    puede: [
      'Ver y administrar todas las afiliaciones, zonas, puntos y mediciones.',
      'Crear y editar zonas dibujándolas en el mapa (página Zonas).',
      'Crear cuentas de cualquier nivel, incluido otro superadministrador.',
      'Crear, editar, desactivar y eliminar puntos de cualquier zona.',
      'Registrar, mover, renombrar y eliminar mediciones.',
      'Usar Reintentar análisis en una medición (solo superadministradores).',
    ],
    noPuede: [
      'No tiene restricciones de alcance dentro de la aplicación.',
    ],
  },
  {
    rol: 'Administrador',
    puede: [
      'Ver los datos de su afiliación.',
      'Crear cuentas de técnico y de cliente, y colaboradores temporales.',
      'Ver la lista de usuarios de su afiliación y editar, desactivar o eliminar a sus técnicos y clientes.',
      'Crear, editar, desactivar y eliminar puntos de su afiliación.',
      'Registrar, mover, renombrar y eliminar mediciones.',
    ],
    noPuede: [
      'Crear, editar ni eliminar a otros administradores o superadministradores.',
      'Crear o editar zonas.',
      'Usar Reintentar análisis.',
      'Ver datos de otras afiliaciones.',
    ],
  },
  {
    rol: 'Técnico',
    puede: [
      'Ver los datos de su afiliación.',
      'Registrar mediciones con Nueva medición.',
      'Crear puntos en su afiliación.',
      'Mover y eliminar mediciones.',
      'Crear cuentas de cliente.',
    ],
    noPuede: [
      'Editar, desactivar o eliminar puntos.',
      'Renombrar fotos.',
      'Ver la lista de usuarios ni crear técnicos o administradores.',
      'Crear o editar zonas.',
    ],
  },
  {
    rol: 'Cliente',
    puede: [
      'Consultar el dashboard, la galería y la ficha de cada medición de su afiliación.',
      'Descargar las imágenes y ver cada punto en el mapa.',
      'Editar su propio perfil en Configuración.',
    ],
    noPuede: [
      'Registrar, mover ni eliminar mediciones.',
      'Entrar a Puntos o Usuarios, ni crear cuentas.',
    ],
  },
];

// Figures from the final test set (1,245 photos), final report Table XI (p. 36).
// Area and level are computed over the plate, as the app does.
const METRICAS = [
  { nombre: 'IoU', yolo: '0,620', unet: '0,809' },
  { nombre: 'F1', yolo: '0,766', unet: '0,894' },
  { nombre: 'Error medio del área', yolo: '3,43 pp', unet: '1,24 pp' },
  { nombre: 'Nivel ISO asignado correctamente', yolo: '77,9%', unet: '94,2%' },
  { nombre: 'Fotos con corrosión en las que la detecta', yolo: '99,9%', unet: '99,9%' },
];

// ── Styles ──

const MEDIDA = '68ch';

const parrafo = {
  margin: 0, maxWidth: MEDIDA, fontSize: 16, lineHeight: 1.65,
  color: 'var(--text-primary)', textWrap: 'pretty',
};

const parrafoSecundario = { ...parrafo, fontSize: 15, color: 'var(--text-secondary)' };

const lista = {
  margin: 0, paddingLeft: 22, maxWidth: MEDIDA, display: 'flex', flexDirection: 'column', gap: 8,
  fontSize: 16, lineHeight: 1.6, color: 'var(--text-primary)',
};

const h2Style = {
  margin: 0, fontFamily: 'var(--font-ui)', fontWeight: 800, fontSize: 22,
  color: 'var(--text-primary)', letterSpacing: '-0.01em', lineHeight: 1.2, textWrap: 'balance',
};

const h3Style = {
  margin: '12px 0 0', fontFamily: 'var(--font-ui)', fontWeight: 700, fontSize: 17,
  color: 'var(--text-primary)', lineHeight: 1.3,
};

const marcoTabla = {
  overflowX: 'auto', background: 'var(--bg-card-solid)', border: '1px solid var(--border)',
  borderRadius: 12, boxShadow: 'var(--shadow-sm)',
};

const tabla = {
  width: '100%', borderCollapse: 'collapse', fontFamily: 'var(--font-ui)', fontSize: 15,
  color: 'var(--text-primary)', fontVariantNumeric: 'tabular-nums',
};

const caption = {
  captionSide: 'top', textAlign: 'left', padding: '12px 14px 4px',
  fontSize: 13, color: 'var(--text-muted)', fontWeight: 600,
};

const th = {
  textAlign: 'left', padding: '10px 14px', fontWeight: 700, fontSize: 13,
  color: 'var(--text-secondary)', background: 'var(--bg-inset)',
  borderBottom: '1px solid var(--border-strong)', verticalAlign: 'bottom',
};

const td = {
  padding: '12px 14px', borderTop: '1px solid var(--border)', verticalAlign: 'top', lineHeight: 1.5,
};

const listaCelda = {
  margin: 0, paddingLeft: 18, display: 'flex', flexDirection: 'column', gap: 4,
};

// ── Pieces ──

function Seccion({ id, titulo, children }) {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-titulo`}
      style={{ display: 'flex', flexDirection: 'column', gap: 14, scrollMarginTop: 80 }}
    >
      <h2 id={`${id}-titulo`} style={h2Style}>{titulo}</h2>
      {children}
    </section>
  );
}

// Name of a control as it appears on screen.
function Ui({ children }) {
  return <strong style={{ fontWeight: 650, color: 'var(--text-primary)' }}>{children}</strong>;
}

function TablaConMarco({ etiqueta, children }) {
  return (
    // Focusable region: on narrow screens the table scrolls horizontally and must be keyboard-reachable.
    <div role="region" aria-label={etiqueta} tabIndex={0} style={marcoTabla}>
      {children}
    </div>
  );
}

// ── Page ──

function desplazarAAncla(hash) {
  let id = hash.slice(1);
  try { id = decodeURIComponent(id); } catch { /* malformed anchor: use as is */ }
  document.getElementById(id)?.scrollIntoView({ block: 'start' });
}

export default function QuePixelRustPage() {
  // Pages load with lazy(): arriving with an #anchor, the browser tries to jump before
  // the section exists. Scroll here once mounted, and on index link clicks (<Link>s
  // that change `hash` without reloading).
  const { hash } = useLocation();
  useEffect(() => {
    if (hash) desplazarAAncla(hash);
  }, [hash]);
  // Clicking a link whose hash is already current does not change `hash`, so the
  // effect does not run; scroll here so the link always responds.
  const alPulsarAncla = (destino) => () => {
    if (destino === hash) desplazarAAncla(destino);
  };

  return (
    <div style={{
      maxWidth: 820, margin: '0 auto', padding: '24px 16px 72px',
      display: 'flex', flexDirection: 'column', gap: 44,
    }}>
      {/* Intro */}
      <section
        aria-label="Presentación"
        style={{
          background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: 14,
          boxShadow: 'var(--shadow-sm)', padding: '22px 22px 20px',
          display: 'flex', flexDirection: 'column', gap: 18,
        }}
      >
        <p style={{ ...parrafo, fontSize: 18, lineHeight: 1.6 }}>
          PixelRust mide la corrosión de láminas de acero galvanizado, es decir, acero protegido con
          un recubrimiento de zinc, a partir de una fotografía. Un modelo de inteligencia artificial
          identifica, píxel por píxel, las zonas con corrosión, calcula qué porcentaje de la imagen
          ocupan y traduce ese porcentaje a un nivel de la norma ISO 10289. Cada medición queda
          guardada en su punto, con su fecha y el clima del lugar, para seguir la evolución de una
          misma lámina en el tiempo.
        </p>
        <p style={parrafoSecundario}>
          La aplicación se desarrolló como proyecto final del programa de Ingeniería Electrónica.
          Esta guía explica para qué sirve, cómo se usa y cómo interpretar sus resultados.
        </p>

        <nav aria-label="Contenido de la guía" style={{ borderTop: '1px solid var(--border)', paddingTop: 14 }}>
          <h2 style={{ ...h2Style, fontSize: 15, color: 'var(--text-secondary)', marginBottom: 8 }}>
            En esta guía
          </h2>
          <ul style={{
            margin: 0, padding: 0, listStyle: 'none',
            display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: '6px 20px',
          }}>
            {SECCIONES.map(({ id, titulo }) => (
              <li key={id}>
                <Link
                  to={{ hash: `#${id}` }}
                  onClick={alPulsarAncla(`#${id}`)}
                  style={{
                    color: 'var(--accent-amber)', fontWeight: 600, fontSize: 15,
                    textUnderlineOffset: 3, textDecorationThickness: 1,
                  }}
                >
                  {titulo}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </section>

      {/* Why it exists */}
      <Seccion id="por-que" titulo="Por qué existe">
        <p style={parrafo}>
          La corrosión del acero galvanizado avanza sin aviso y, sin un monitoreo constante,
          termina en reparaciones costosas o en fallas estructurales; se estima que sus pérdidas
          equivalen a cerca del 3% del PIB mundial cada año. Hoy se detecta, casi siempre, por
          inspección visual: una persona recorre la estructura y juzga a ojo cuánto se ha
          deteriorado. Ese método es subjetivo, porque depende del criterio de cada inspector; es
          lento y exige desplazarse hasta el sitio. Los sensores electrónicos de monitoreo son
          precisos, pero su costo, su instalación, su alimentación y su mantenimiento los limitan
          a unos pocos puntos críticos.
        </p>
        <p style={parrafo}>
          PixelRust propone una alternativa con un dispositivo de uso cotidiano. Una foto tomada con
          el celular se convierte en una cifra objetiva, el porcentaje de área corroída, y en un
          nivel estandarizado. Como el mismo modelo califica todas las fotos con el mismo criterio,
          las mediciones de distintas fechas y de distintos puntos se pueden comparar entre sí.
        </p>
      </Seccion>

      {/* How it works */}
      <Seccion id="como-funciona" titulo="Cómo funciona">
        <p style={parrafoSecundario}>De la foto al registro, en cinco pasos.</p>
        <ol style={{ ...lista, gap: 14 }}>
          <li>
            <strong>Tomas o eliges la foto.</strong> Formato JPG o PNG, de hasta 50 MB.
          </li>
          <li>
            <strong>Eliges el punto.</strong> Cada medición se guarda en un punto que ya existe: una
            ubicación exacta, como una lámina o un sector de una estructura, que pertenece a una zona.
          </li>
          <li>
            <strong>La inteligencia artificial la analiza.</strong> La foto se sube a Amazon S3 y un
            servicio en la nube de AWS ejecuta el modelo, que marca los píxeles con corrosión. El
            proceso tarda unos segundos; la pantalla muestra el avance de la subida y un contador
            mientras se analiza.
          </li>
          <li>
            <strong>Recibes el resultado.</strong> El porcentaje de área corroída y el nivel
            correspondiente de la norma ISO 10289.
          </li>
          <li>
            <strong>Queda registrada.</strong> La medición aparece en la galería, dentro de su punto,
            y alimenta los indicadores, el mapa y las gráficas del dashboard. Junto con ella se guarda
            el clima del lugar en la fecha de la captura: temperatura, humedad, precipitación y viento.
          </li>
        </ol>
        <p style={parrafoSecundario}>
          La aplicación web se publica en Vercel; las fotos, los resultados y el análisis viven en AWS.
        </p>
      </Seccion>

      {/* How the % is computed (visual pipeline with real photos) */}
      <Seccion id="como-se-calcula" titulo="Cómo se calcula el porcentaje de corrosión">
        <p style={parrafo}>
          Para evitar que el piso, el soporte o el fondo diluyan la medición, PixelRust ejecuta un
          proceso en <strong>dos etapas de visión por computadora</strong>: primero aísla la placa
          metálica y luego mide qué proporción de esa placa presenta corrosión.
        </p>

        {/* Visual formula card */}
        <div
          style={{
            background: 'var(--bg-inset)',
            border: '1px solid var(--border-strong)',
            borderRadius: 12,
            padding: '14px 18px',
            fontFamily: 'var(--font-data)',
            fontSize: 13,
            color: 'var(--text-primary)',
            lineHeight: 1.55,
          }}
        >
          <div style={{ fontSize: 11, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em', marginBottom: 4 }}>
            Fórmula sobre la placa detectada
          </div>
          <strong>% de área corroída</strong> = (Píxeles con corrosión dentro de la placa ÷ Píxeles totales de la placa) × 100
        </div>

        {/* 3-step visual sequence with real model images */}
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
            gap: 14,
          }}
        >
          {[
            {
              paso: '1. Foto original',
              img: '/guia/paso1-original.jpg',
              alt: 'Fotografía original de una lámina galvanizada con óxido, enmarcada con cinta amarilla sobre una mesa de madera, en interiores',
              detalle: `La cámara captura tanto la lámina galvanizada (${formatoPct(EJEMPLO_PCT_PLACA_EN_CUADRO)} del cuadro) como el entorno que la rodea (${formatoPct(EJEMPLO_PCT_FONDO)} de fondo).`,
            },
            {
              paso: '2. Placa detectada (base 100%)',
              img: '/guia/paso2-placa.jpg',
              alt: 'Placa aislada por el modelo separador con contorno verde esmeralda y fondo oscurecido',
              detalle:
                'El primer modelo recorta la lámina (contorno verde) y descarta el fondo. Solo los píxeles dentro de este borde cuentan como el 100%.',
            },
            {
              paso: `3. Corrosión sobre la placa (${formatoPct(EJEMPLO_PCT_PLACA)})`,
              img: '/guia/paso3-corrosion.jpg',
              alt: 'Máscara de segmentación de corrosión en rojo sobre la placa delimitada en verde',
              detalle: `La red U-Net marca píxel por píxel el óxido dentro de la placa (rojo): ${formatoPct(EJEMPLO_PCT_PLACA)} de la lámina, según la estimación del modelo.`,
            },
          ].map((item) => (
            <figure
              key={item.paso}
              style={{
                margin: 0,
                background: 'var(--bg-card-solid)',
                border: '1px solid var(--border)',
                borderRadius: 12,
                overflow: 'hidden',
                boxShadow: 'var(--shadow-sm)',
                display: 'flex',
                flexDirection: 'column',
              }}
            >
              <img
                src={item.img}
                alt={item.alt}
                loading="lazy"
                style={{ width: '100%', aspectRatio: '3 / 2', objectFit: 'contain', display: 'block', borderBottom: '1px solid var(--border)' }}
              />
              <figcaption style={{ padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 5 }}>
                <div style={{ fontFamily: 'var(--font-ui)', fontWeight: 700, fontSize: 14, color: 'var(--text-primary)' }}>
                  {item.paso}
                </div>
                <div style={{ fontFamily: 'var(--font-ui)', fontSize: 13, lineHeight: 1.5, color: 'var(--text-secondary)' }}>
                  {item.detalle}
                </div>
              </figcaption>
            </figure>
          ))}
        </div>

        {/* What is measured and how to frame it */}
        <h3 style={h3Style}>¿Sobre qué se mide el porcentaje?</h3>
        <p style={parrafo}>
          PixelRust mide sobre la <strong>placa</strong> cuando logra reconocerla. Si no la reconoce,
          mide sobre la <strong>foto completa</strong> y el resultado queda diluido por el fondo: la
          misma corrosión parece menor porque el piso o el soporte cuentan como superficie. En ese
          caso la aplicación lo avisa en el resultado.
        </p>

        <div
          role="group"
          aria-label="Mismo óxido medido sobre la placa y sobre la foto completa"
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
            gap: 14,
          }}
        >
          {[
            { etiqueta: 'Sobre la placa', valor: EJEMPLO_PCT_PLACA, nota: 'Lo que PixelRust informa cuando reconoce la placa.' },
            { etiqueta: 'Sobre la foto completa', valor: EJEMPLO_PCT_FOTO, nota: 'Lo que saldría si el fondo contara como superficie.' },
          ].map((c) => (
            <div
              key={c.etiqueta}
              style={{
                background: 'var(--bg-card-solid)', border: '1px solid var(--border)', borderRadius: 12,
                boxShadow: 'var(--shadow-sm)', padding: '14px 16px', fontFamily: 'var(--font-ui)',
              }}
            >
              <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-secondary)' }}>{c.etiqueta}</div>
              <div style={{ fontSize: 30, fontWeight: 800, color: 'var(--text-primary)', fontVariantNumeric: 'tabular-nums', lineHeight: 1.2 }}>
                {formatoPct(c.valor)}
              </div>
              <div style={{ fontSize: 13, lineHeight: 1.5, color: 'var(--text-secondary)', marginTop: 2 }}>{c.nota}</div>
            </div>
          ))}
        </div>
        <p style={parrafoSecundario}>
          Ejemplo con la foto de arriba. Ambas cifras son estimaciones del modelo para los mismos
          píxeles de óxido; solo cambia la superficie que se toma como 100%.
        </p>

        <h3 style={h3Style}>Cómo encuadrar la foto</h3>
        <ul style={lista}>
          <li>
            <strong>Placa completa a la vista.</strong> Si las esquinas quedan cortadas, cambia la
            superficie sobre la que se calcula el porcentaje.
          </li>
          <li>
            <strong>De frente.</strong> Con la cámara paralela a la lámina la perspectiva no deforma
            las proporciones.
          </li>
          <li>
            <strong>Buena luz, sin reflejos ni sombras fuertes.</strong> Las sombras y los brillos del
            galvanizado pueden confundirse con corrosión.
          </li>
          <li>
            <strong>Cerca, pero sin cortar la placa.</strong> Una lámina muy pequeña en la imagen
            pierde detalle y el modelo delimita peor las manchas finas.
          </li>
          <li>Foto nítida, sin movimiento, y sin objetos encima de la lámina.</li>
        </ul>
      </Seccion>

      {/* Quick guide */}
      <Seccion id="guia" titulo="Guía rápida de uso">
        <h3 style={h3Style}>Registrar una medición</h3>
        <ol style={lista}>
          <li>
            Pulsa <Ui>Nueva medición</Ui> en el menú lateral. El mismo botón está en el dashboard y,
            como botón flotante, en la galería.
          </li>
          <li>
            En <Ui>1. Imagen</Ui>, arrastra la foto al recuadro o haz clic en él para elegirla.
            Puedes darle un nombre, que es opcional. También puedes elegir varias imágenes a la vez
            (hasta 20 por tanda); ver más abajo.
          </li>
          <li>
            En <Ui>2. Punto de medición</Ui>, escribe en <Ui>Buscar punto</Ui> y elige el punto.
          </li>
          <li>
            En <Ui>3. Fecha de la medición</Ui>, responde <Ui>¿Es una medición tomada en el pasado?</Ui>.
            Si eliges <Ui>Sí</Ui>, indica la fecha real de la captura.
          </li>
          <li>
            En <Ui>4. Detalles (opcional)</Ui> puedes agregar notas.
          </li>
          <li>
            Pulsa <Ui>Analizar imagen</Ui>.
          </li>
        </ol>

        <h3 style={h3Style}>Subir varias imágenes a la vez</h3>
        <p style={parrafo}>
          Si eliges dos o más imágenes, el recuadro se reemplaza por una lista donde puedes
          renombrar cada foto o quitarla, y <Ui>Agregar más imágenes</Ui> hasta completar 20. El punto,
          la fecha y las notas son comunes a toda la tanda. El botón pasa a decir{' '}
          <Ui>Analizar N imágenes</Ui> (N es el número de imágenes en la lista). Las fotos se analizan
          una tras otra; si alguna falla, las demás continúan y puedes usar <Ui>Reintentar</Ui> en la
          fila afectada. Al terminar, el resumen ofrece <Ui>Subir más imágenes</Ui> o{' '}
          <Ui>Ver en la galería</Ui>.
        </p>

        <h3 style={h3Style}>Ver el resultado</h3>
        <p style={parrafo}>
          Al terminar aparece una tarjeta con el <Ui>Tipo de corrosión</Ui>, el porcentaje grande
          rotulado <Ui>Área corroída</Ui> y la foto analizada. Desde ahí puedes pulsar{' '}
          <Ui>Subir otra imagen</Ui> o <Ui>Ver en galería</Ui>, que abre directamente la carpeta del
          punto. Junto al nivel hay un botón <Ui>i</Ui>: al pulsarlo se despliega la tabla de niveles
          de la norma ISO 10289 con el nivel de esa foto resaltado. El mismo botón acompaña al nivel en
          toda la aplicación.
        </p>

        <h3 style={h3Style}>La galería: zona, punto y fotos</h3>
        <p style={parrafo}>
          La <Ui>Galería</Ui> se organiza como carpetas en tres niveles: zona, punto y fotos. Una zona
          es un área geográfica dibujada en el mapa que agrupa varios puntos. Si tu cuenta tiene acceso
          a una sola zona, la galería abre directamente en sus puntos; el superadministrador ve primero
          las zonas. Cada punto es una carpeta que se abre con <Ui>Abrir</Ui>.
        </p>
        <p style={parrafo}>
          Dentro de un punto puedes buscar fotos por nombre o notas, ordenarlas con <Ui>Orden</Ui>{' '}
          (más recientes, más antiguas, mayor o menor corrosión), filtrarlas por <Ui>Nivel</Ui> y
          acotarlas por fecha con <Ui>Filtrar por fecha</Ui>, que permite elegir un día o un rango. Si
          el punto tiene lotes de subida, aparecen como carpetas dentro del punto y se abren para ver
          sus fotos. Al pulsar una foto se abre su
          ficha, con las pestañas <Ui>Original</Ui> y <Ui>Segmentación</Ui>, el botón{' '}
          <Ui>Descargar</Ui> y el botón <Ui>Ver en mapa</Ui>, que lleva al dashboard con ese punto
          seleccionado.
        </p>

        <h3 style={h3Style}>Mover o eliminar fotos</h3>
        <ol style={lista}>
          <li>Dentro de un punto, pulsa <Ui>Seleccionar</Ui> y marca las fotos, o pulsa <Ui>Seleccionar las N visibles</Ui> (N es el número de fotos que se ven con los filtros actuales) para marcarlas todas de una vez.</li>
          <li>
            Para cambiarlas de punto, pulsa <Ui>Mover a…</Ui>, elige el <Ui>Punto destino</Ui> y
            confirma con <Ui>Mover</Ui>. El superadministrador elige además la zona.
          </li>
          <li>
            Para borrarlas, pulsa <Ui>Eliminar</Ui> y confirma. Se eliminan la foto y su análisis.
          </li>
          <li>Con <Ui>Cancelar</Ui> sales del modo de selección sin cambios.</li>
        </ol>
        <p style={parrafoSecundario}>
          Cada operación admite hasta 100 fotos. Una medición suelta también se elimina desde su ficha,
          con <Ui>Eliminar medición</Ui>. Mover y eliminar están disponibles para superadministrador,
          administrador y técnico.
        </p>

        <h3 style={h3Style}>El dashboard</h3>
        <p style={parrafo}>
          El <Ui>Dashboard</Ui> resume el estado de tus puntos. Arriba muestra el bloque{' '}
          <Ui>Estado general del sistema</Ui> con cuatro indicadores: <Ui>Puntos por nivel</Ui> (cuántos puntos
          hay en cada nivel y cuántos aún no tienen mediciones), <Ui>Punto más crítico</Ui> (el de mayor
          porcentaje promedio en su último día medido), <Ui>Subieron de nivel</Ui> (puntos cuyo nivel de
          su último día medido es mayor que el del día medido anterior, dentro de los últimos {VENTANA_DIAS} días) y{' '}
          <Ui>Medidos en {VENTANA_DIAS} días</Ui> (cuántos puntos tienen una medición reciente y cuál es el más
          atrasado). Todos se calculan con el último día medido de cada punto, para que una tanda grande
          de fotos en un mismo punto no los distorsione. Junto a los indicadores está la tarjeta{' '}
          <Ui>Tendencia del área corroída</Ui>, que muestra la evolución del punto que elijas en el
          mapa. Debajo hay tres paneles: la lista desplegable de zonas y puntos, el{' '}
          <Ui>Mapa de ubicaciones</Ui>, con cada ubicación coloreada según el nivel de su última
          medición, y el <Ui>Detalle de ubicación</Ui> del punto elegido, con el clima de su última
          captura. Al final, el acordeón <Ui>Línea de tiempo de mediciones</Ui> se despliega para
          ver el historial cronológico de inspecciones y lotes procesados.
        </p>
      </Seccion>

      {/* How to read the result */}
      <Seccion id="resultado" titulo="Cómo leer el resultado">
        <p style={parrafo}>
          El <strong>área corroída</strong> es el porcentaje de la superficie de la placa que el modelo
          marcó como corrosión. La aplicación reconoce la placa metálica de forma automática y
          calcula el porcentaje sobre ella; si no logra reconocerla, lo calcula sobre la foto
          completa y lo indica en el resultado. Con ese porcentaje se asigna el nivel, según la norma ISO 10289, que
          califica piezas con recubrimientos metálicos, como el zinc del galvanizado, por la fracción
          de superficie afectada.
        </p>

        <TablaConMarco etiqueta="Niveles de corrosión según ISO 10289">
          <table style={tabla}>
            <caption style={caption}>Niveles de corrosión según ISO 10289</caption>
            <thead>
              <tr>
                <th scope="col" style={th}>Nivel</th>
                <th scope="col" style={th}>Área corroída</th>
                <th scope="col" style={th}>Qué indica</th>
              </tr>
            </thead>
            <tbody>
              {NIVELES.map((n, i) => (
                <tr key={n.status}>
                  <th scope="row" style={{ ...td, textAlign: 'left', fontWeight: 700, whiteSpace: 'nowrap' }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
                      <NivelIcon nivel={i} size={22} color={nivelColor(i)} />
                      {n.label}
                    </span>
                  </th>
                  <td style={{ ...td, whiteSpace: 'nowrap' }}>{n.range}</td>
                  <td style={{ ...td, color: 'var(--text-secondary)' }}>{DESCRIPCION_NIVEL[i]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TablaConMarco>

        <h3 style={h3Style}>Alcance del resultado</h3>
        <ul style={lista}>
          <li>
            El porcentaje se calcula sobre la placa cuando la aplicación la reconoce. Si no la reconoce,
            se calcula sobre la foto completa y entonces depende del encuadre y de la distancia de
            captura. En ambos casos es una estimación del modelo, no una medida del área física.
            Los consejos para encuadrar están en{' '}
            <Link to={{ hash: '#como-se-calcula' }} onClick={alPulsarAncla('#como-se-calcula')} style={{ color: 'var(--accent-amber)', fontWeight: 600, textUnderlineOffset: 3 }}>
              Cómo se calcula el %
            </Link>.
          </li>
          <li>
            El modelo se entrenó solo con acero galvanizado; en otros materiales su resultado no está
            validado.
          </li>
          <li>
            La sal depositada, las sombras y los reflejos del galvanizado pueden parecerse a la
            corrosión, sobre todo cuando las manchas de óxido todavía son pequeñas y pálidas.
          </li>
          <li>
            El resultado apoya la decisión de mantenimiento, pero no reemplaza el criterio de un
            especialista.
          </li>
        </ul>
      </Seccion>

      {/* Account levels */}
      <Seccion id="cuentas" titulo="Niveles de cuenta">
        <p style={parrafo}>
          Cada cuenta pertenece a una afiliación, la organización a la que pertenece el usuario. Salvo
          el superadministrador, cada persona solo ve las zonas, los puntos y las mediciones de su
          afiliación. Todas las cuentas pueden editar su perfil en <Ui>Configuración</Ui>.
        </p>

        <TablaConMarco etiqueta="Permisos por nivel de cuenta">
          <table style={tabla}>
            <caption style={caption}>Qué permite cada nivel de cuenta</caption>
            <thead>
              <tr>
                <th scope="col" style={{ ...th, width: '22%' }}>Nivel</th>
                <th scope="col" style={th}>Puede</th>
                <th scope="col" style={th}>No puede</th>
              </tr>
            </thead>
            <tbody>
              {ROLES.map(({ rol, puede, noPuede }) => (
                <tr key={rol}>
                  <th scope="row" style={{ ...td, textAlign: 'left', fontWeight: 700 }}>{rol}</th>
                  <td style={td}>
                    <ul style={listaCelda}>
                      {puede.map(t => <li key={t}>{t}</li>)}
                    </ul>
                  </td>
                  <td style={{ ...td, color: 'var(--text-secondary)' }}>
                    <ul style={listaCelda}>
                      {noPuede.map(t => <li key={t}>{t}</li>)}
                    </ul>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TablaConMarco>
        <p style={parrafoSecundario}>
          Un punto solo se puede eliminar cuando no tiene mediciones; si las tiene, primero hay que
          moverlas o eliminarlas.
        </p>
      </Seccion>

      {/* Accuracy */}
      <Seccion id="precision" titulo="Precisión del modelo">
        <p style={parrafo}>
          El modelo que analiza las fotos hoy es una red <strong>U-Net</strong>, diseñada
          específicamente para segmentar imágenes. Marca como corrosión cada píxel cuya salida del
          modelo supera el umbral de 0,5. Se comparó con <strong>YOLOv8n-seg</strong>, una red de
          segmentación más liviana, y la U-Net obtuvo mejores resultados.
        </p>
        <p style={parrafo}>
          Ambos modelos se calificaron con el mismo examen: 1.245 fotos que no vieron durante el
          entrenamiento, comparando píxel por píxel la máscara del modelo con la máscara marcada por
          una persona.
        </p>

        <TablaConMarco etiqueta="Resultados de los modelos en el conjunto de prueba">
          <table style={tabla}>
            <caption style={caption}>Resultados en el conjunto de prueba (1.245 fotos)</caption>
            <thead>
              <tr>
                <th scope="col" style={th}>Métrica</th>
                <th scope="col" style={{ ...th, textAlign: 'right' }}>YOLOv8n-seg (alternativa comparada)</th>
                <th scope="col" style={{ ...th, textAlign: 'right' }}>U-Net (en uso)</th>
              </tr>
            </thead>
            <tbody>
              {METRICAS.map(({ nombre, yolo, unet }) => (
                <tr key={nombre}>
                  <th scope="row" style={{ ...td, textAlign: 'left', fontWeight: 600 }}>{nombre}</th>
                  <td style={{ ...td, textAlign: 'right' }}>{yolo}</td>
                  <td style={{ ...td, textAlign: 'right' }}>{unet}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TablaConMarco>

        <ul style={lista}>
          <li>
            <strong>IoU</strong> (intersección sobre unión): divide la zona en la que coinciden la
            máscara del modelo y la real entre toda la zona que abarcan las dos juntas; vale 1 si
            coinciden por completo y 0 si no se tocan.
          </li>
          <li>
            <strong>F1</strong>: combina la precisión, qué parte de lo marcado es corrosión de verdad,
            y la sensibilidad, qué parte de la corrosión real se encontró.
          </li>
          <li>
            <strong>Error medio del área</strong>: diferencia promedio entre el % de área corroída que
            calcula el modelo y el de la máscara de referencia, medida sobre la lámina. Se expresa en
            puntos porcentuales (pp): si la referencia dice 20% y el modelo 21%, el error es 1 pp.
          </li>
          <li>
            <strong>Nivel asignado correctamente</strong>: proporción de fotos en las que el nivel
            ISO 10289 calculado sobre la lámina coincide con el de la máscara de referencia.
          </li>
        </ul>
        <p style={parrafoSecundario}>
          En la práctica, los dos modelos casi nunca pasan por alto una lámina corroída; la diferencia
          está en qué tan bien delimitan la mancha, y eso se refleja en el porcentaje de área.
        </p>
      </Seccion>

      {/* Video */}
      <Seccion id="video" titulo="Video del proyecto">
        <div style={{
          position: 'relative', width: '100%', aspectRatio: '16 / 9',
          borderRadius: 14, overflow: 'hidden',
          background: 'var(--bg-inset)', border: '1px solid var(--border)',
        }}>
          {VIDEO_URL ? (
            <iframe
              src={VIDEO_URL}
              title="Video del proyecto PixelRust"
              allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
              allowFullScreen
              style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', border: 0 }}
            />
          ) : (
            <div style={{
              position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column',
              alignItems: 'center', justifyContent: 'center', gap: 10, textAlign: 'center', padding: 16,
            }}>
              <IconoReproducir size={48} style={{ color: 'var(--text-faint)' }} />
              <span style={{ fontSize: 16, fontWeight: 600, color: 'var(--text-muted)' }}>
                Próximamente: video del proyecto
              </span>
            </div>
          )}
        </div>
      </Seccion>
    </div>
  );
}
