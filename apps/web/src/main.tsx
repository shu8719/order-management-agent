import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles/styles.css';
import { App } from './app/App';

const root = document.getElementById('root');
if (!root) throw new Error('#root が見つからない');

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
