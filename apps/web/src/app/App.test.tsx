import { render, screen } from '@testing-library/react';
import { App } from './App';

describe('App', () => {
  it('見出し「受発注AI」が表示される', () => {
    render(<App />);
    expect(screen.getByRole('heading', { name: '受発注AI' })).toBeInTheDocument();
  });
});
