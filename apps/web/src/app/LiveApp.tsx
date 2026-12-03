import { useCallback, useState } from 'react';
import { createLiveDataSource } from './shared/data/live-data-source';
import type { LiveConfig } from './shared/data/select-data-source';
import { createApiClient } from './shared/live/api-client';
import { createAuthorizedFetch } from './shared/live/authorized-fetch';
import { createFirebaseServices } from './shared/live/firebase-services';
import type { Session } from './shared/live/session';
import { AuthenticatedApp } from './AuthenticatedApp';

/**
 * 本物版 (VITE_DATA_SOURCE=live)。Firebase Auth でログインし、API (openapi-fetch) と
 * Firestore の購読でデータを読む。API に断られたら (401・403)、トークンを取り直して一度だけ
 * 再試行し、それでも断られたらログアウトしてログイン画面へ戻す。
 */
export function LiveApp({ config }: { config: LiveConfig }) {
  const [services] = useState(() => createFirebaseServices(config));
  const createDataSource = useCallback(
    (session: Session) =>
      createLiveDataSource({
        session,
        firestore: services.firestore,
        api: createApiClient({
          baseUrl: config.apiBaseUrl,
          fetch: createAuthorizedFetch({
            getIdToken: (forceRefresh) => services.auth.getIdToken(forceRefresh),
            onUnauthorized: () => void services.auth.signOut(),
          }),
        }),
      }),
    [config.apiBaseUrl, services],
  );
  return <AuthenticatedApp auth={services.auth} createDataSource={createDataSource} />;
}
