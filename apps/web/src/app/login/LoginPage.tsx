import { useId, useState, type SubmitEvent } from 'react';
import { useAuthActions } from '../shared/auth/auth-actions';
import { SignInError } from '../shared/live/session';
import { signInMessages } from './login-messages';
import './LoginPage.css';

/**
 * ログイン。本物版は Firebase Auth でログインし、ログインの状態が変わると画面が移る
 * (src/app/AuthenticatedApp.tsx)。架空データ版は見た目だけで、送信しても何も起きない。
 */
export function LoginPage() {
  const { signIn } = useAuthActions();
  const emailId = useId();
  const passwordId = useId();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [signingIn, setSigningIn] = useState(false);

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!signIn) return;
    setError(null);
    setSigningIn(true);
    try {
      await signIn(email, password);
    } catch (caught) {
      setError(signInMessages[caught instanceof SignInError ? caught.code : 'unknown']);
    } finally {
      setSigningIn(false);
    }
  }

  return (
    <main className="login-page">
      <div className="login-page-card">
        <p className="login-page-brand">受発注AI</p>
        <h1 className="login-page-title">ログイン</h1>
        <form className="login-page-form" onSubmit={(event) => void handleSubmit(event)}>
          <div className="login-page-field">
            <label htmlFor={emailId}>メールアドレス</label>
            <input
              id={emailId}
              className="input"
              type="email"
              name="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.currentTarget.value)}
            />
          </div>
          <div className="login-page-field">
            <label htmlFor={passwordId}>パスワード</label>
            <input
              id={passwordId}
              className="input"
              type="password"
              name="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.currentTarget.value)}
            />
          </div>
          <p className="login-page-error" role="alert">
            {error ?? ''}
          </p>
          <button
            type="submit"
            className="button button-primary login-page-submit"
            disabled={signingIn}
          >
            ログイン
          </button>
        </form>
        <p className="login-page-note">招待されたメールアドレスでログインします。</p>
      </div>
    </main>
  );
}
