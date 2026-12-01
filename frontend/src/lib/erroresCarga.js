// A chunk-load error happens when the browser asks for a lazy page whose file no
// longer exists (a new deploy replaced it) or the network dropped mid-download.
// React.lazy caches the rejected promise, so re-rendering never helps: only a full
// reload fetches the new index and its chunks.
const PATRON_ERROR_DE_CARGA =
  /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|ChunkLoadError|Loading chunk \d+ failed/i;

export function esErrorDeCarga(error) {
  if (!error) return false;
  const texto = `${error.name ?? ''} ${error.message ?? (typeof error === 'string' ? error : '')}`;
  return PATRON_ERROR_DE_CARGA.test(texto);
}
