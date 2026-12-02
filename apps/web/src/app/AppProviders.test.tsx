import { render, screen } from '@testing-library/react';
import { MotionConfigContext } from 'motion/react';
import { use } from 'react';
import { createFixtureDataSource } from './shared/data/fixture-data-source';
import { AppProviders } from './AppProviders';

function MotionProbe() {
  const { reducedMotion } = use(MotionConfigContext);
  return <p>reducedMotion: {reducedMotion}</p>;
}

describe('AppProviders', () => {
  it('アプリの根元で MotionConfig reducedMotion="user" を効かせる', () => {
    render(
      <AppProviders dataSource={createFixtureDataSource()}>
        <MotionProbe />
      </AppProviders>,
    );
    expect(screen.getByText('reducedMotion: user')).toBeInTheDocument();
  });
});
