// Typography shared by the gallery cards (CarpetaCard, MedicionCard) and their skeletons,
// so each line's height is the same loaded or not.
export const CARD_TITULO_STYLE = {
  fontFamily: 'var(--font-ui)', fontWeight: 700, fontSize: 15, lineHeight: 1.2,
  whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
};
export const CARD_SUBTITULO_STYLE = {
  fontSize: 12, marginTop: 2, fontFamily: 'var(--font-ui)',
};
export const CARD_PILDORA_STYLE = {
  padding: '7px 14px', borderRadius: 999,
  fontFamily: 'var(--font-ui)', fontWeight: 600, fontSize: 12, lineHeight: 1, flexShrink: 0,
};
