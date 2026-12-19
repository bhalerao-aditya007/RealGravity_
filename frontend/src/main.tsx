import React from 'react';
import ReactDOM from 'react-dom/client';
import '@fontsource/noto-sans-telugu/400.css';
import '@fontsource/noto-sans-telugu/600.css';
import '@fontsource/noto-sans-telugu/700.css';
import '@fontsource/noto-sans-devanagari/400.css';
import '@fontsource/noto-sans-devanagari/600.css';
import '@fontsource/noto-sans-devanagari/700.css';
import App from './App';
import './index.css';
import { initI18n } from '@/i18n';
import { validateLayout } from '@/nav/validate';
import { GRID } from '@/nav/grid';
import { initMaterials } from '@/three/materials';
import { primeCache } from '@/nav/astar';

initI18n();

// The layout validator runs at startup — a bad layout fails loudly, not silently.
const errs = validateLayout(GRID);
if (errs.length) {
  const el = document.createElement('div');
  el.style.cssText = 'font-family:monospace;padding:24px;white-space:pre-wrap;color:#d64545';
  el.textContent = 'Layout validation failed:\n\n' + errs.join('\n');
  document.body.appendChild(el);
  throw new Error(errs.join('\n'));
}
initMaterials();
primeCache();

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
