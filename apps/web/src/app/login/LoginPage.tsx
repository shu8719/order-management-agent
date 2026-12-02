import { useId, useState, type SubmitEvent } from 'react';
import './LoginPage.css';

// 見た目だけ。送信しても何も起きない (Firebase Auth の組み込みはステップ 6)。
export function LoginPage() {
  const emailId = useId();
  const passwordId = useId();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
  }

  return (
    <main className="login-page">
      <div className="login-page-card">
        <p className="login-page-brand">受発注AI</p>
        <h1 className="login-page-title">ログイン</h1>
        <form className="login-page-form" onSubmit={handleSubmit}>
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
          <button type="submit" className="button button-primary login-page-submit">
            ログイン
          </button>
        </form>
        <p className="login-page-note">招待されたメールアドレスでログインします。</p>
      </div>
    </main>
  );
}
