import React, { createContext, useContext, useState, useCallback, useEffect } from 'react';

// Global context to invalidate the cache of every data hook. Call invalidate() after a
// successful upload, edit or delete to refresh the UI. There is no periodic auto-reload.

// Key of the removed "Actualización automática" preference; cleared on load so older
// browsers stop keeping it.
const LEGACY_AUTOREFRESH_KEY = 'corria-auto-refresh';

const RefreshKeyContext = createContext({
  key: 0,
  invalidate: () => {},
});

export function RefreshKeyProvider({ children }) {
  const [key, setKey] = useState(0);
  const invalidate = useCallback(() => setKey(k => k + 1), []);

  useEffect(() => {
    try {
      localStorage.removeItem(LEGACY_AUTOREFRESH_KEY);
    } catch {
      // localStorage unavailable (private mode, etc.): nothing to clean.
    }
  }, []);

  return (
    <RefreshKeyContext.Provider value={{ key, invalidate }}>
      {children}
    </RefreshKeyContext.Provider>
  );
}

export function useRefreshKey() {
  return useContext(RefreshKeyContext);
}
