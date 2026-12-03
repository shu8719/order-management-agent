import { initializeApp } from 'firebase/app';
import {
  connectAuthEmulator,
  getAuth,
  onIdTokenChanged,
  signInWithEmailAndPassword,
  signOut,
  type Auth,
  type User,
} from 'firebase/auth';
import {
  collection,
  connectFirestoreEmulator,
  doc,
  getFirestore,
  limit,
  onSnapshot,
  orderBy,
  query,
  where,
  type Firestore,
  type QueryConstraint,
} from 'firebase/firestore';
import type { LiveConfig } from '../data/select-data-source';
import type { FirestoreQuery, FirestoreReader } from './firestore-reader';
import {
  SignInError,
  sessionFromClaims,
  signInErrorOf,
  type AuthClient,
  type AuthState,
  type Session,
} from './session';

// 本物版だけが読む Firebase の実装 (App.tsx が本物版のときだけ、別の chunk として読み込む)。
// 単体テストでは、AuthClient と FirestoreReader を差し替える。

async function sessionOf(user: User, forceRefresh: boolean): Promise<Session | null> {
  const result = await user.getIdTokenResult(forceRefresh);
  return sessionFromClaims(user, result.claims);
}

function sameSession(a: AuthState, b: AuthState): boolean {
  if (a.status !== 'signedIn' || b.status !== 'signedIn') return a.status === b.status;
  return JSON.stringify(a.session) === JSON.stringify(b.session);
}

function createAuthClient(auth: Auth): AuthClient {
  let state: AuthState = { status: 'loading' };
  const listeners = new Set<() => void>();
  // トークンを取り直すたび (1 時間ごと) に呼ばれるので、利用者が変わったときだけ知らせる
  const set = (next: AuthState) => {
    if (sameSession(state, next)) return;
    state = next;
    listeners.forEach((listener) => listener());
  };
  onIdTokenChanged(auth, (user) => {
    if (!user) {
      set({ status: 'signedOut' });
      return;
    }
    void sessionOf(user, false).then((session) => {
      // クレーム (会社と役割) の無い利用者は使えないので、ログアウトする
      if (session) set({ status: 'signedIn', session });
      else void signOut(auth);
    });
  });
  return {
    subscribe(onChange) {
      listeners.add(onChange);
      return () => listeners.delete(onChange);
    },
    getState: () => state,
    async signIn(email, password) {
      let user: User;
      try {
        user = (await signInWithEmailAndPassword(auth, email, password)).user;
      } catch (error) {
        throw new SignInError(signInErrorOf(error));
      }
      // 招待のあとにクレームが付くので、トークンを取り直して確かめる (設計書 11 章)
      if (!(await sessionOf(user, true))) {
        await signOut(auth);
        throw new SignInError('not-ready');
      }
    },
    signOut: () => signOut(auth),
    getIdToken: async (forceRefresh) => (await auth.currentUser?.getIdToken(forceRefresh)) ?? null,
  };
}

function constraintsOf(q: FirestoreQuery): QueryConstraint[] {
  return [
    ...(q.where ? [where(q.where[0], q.where[1], q.where[2])] : []),
    ...(q.orderBy ? [orderBy(q.orderBy[0], q.orderBy[1])] : []),
    ...(q.limit ? [limit(q.limit)] : []),
  ];
}

/**
 * Firestore の購読。読む権限が無くなった (停止された・会社が違う) ときは onPermissionDenied を呼ぶ
 * (セキュリティルールは members/{uid}.active を見る。設計書 8.2)。
 */
function createFirestoreReader(db: Firestore, onPermissionDenied: () => void): FirestoreReader {
  const onError = (error: { code: string }) => {
    if (error.code === 'permission-denied') onPermissionDenied();
    else console.error('Firestore の購読に失敗しました', error);
  };
  return {
    watchQuery: (q, onDocs) =>
      onSnapshot(
        query(collection(db, q.collection), ...constraintsOf(q)),
        (snapshot) => onDocs(snapshot.docs.map((d) => ({ id: d.id, data: d.data() }))),
        onError,
      ),
    watchDoc: (path, onDoc) =>
      onSnapshot(doc(db, path), (snapshot) => onDoc(snapshot.data() ?? null), onError),
  };
}

export interface FirebaseServices {
  readonly auth: AuthClient;
  readonly firestore: FirestoreReader;
}

/** 設定から Firebase につなぐ。エミュレータの場所があれば、手元のエミュレータにつなぐ。 */
export function createFirebaseServices(config: LiveConfig): FirebaseServices {
  const app = initializeApp(config.firebase);
  const auth = getAuth(app);
  const db = getFirestore(app);
  const { authUrl, firestoreHost } = config.emulators;
  if (authUrl) connectAuthEmulator(auth, authUrl, { disableWarnings: true });
  if (firestoreHost) {
    const [host = '127.0.0.1', port = '8080'] = firestoreHost.split(':');
    connectFirestoreEmulator(db, host, Number(port));
  }
  const authClient = createAuthClient(auth);
  return {
    auth: authClient,
    firestore: createFirestoreReader(db, () => void authClient.signOut()),
  };
}
