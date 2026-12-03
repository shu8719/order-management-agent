import { signInErrorOf, sessionFromClaims } from './session';

describe('sessionFromClaims (トークンのクレームから、役割と会社を読む)', () => {
  const user = { uid: 'u1', displayName: '佐藤 花子', email: 'sato@example.com' };

  it('tenantId と role から、画面の出し分けに渡す利用者を作る', () => {
    expect(
      sessionFromClaims(user, {
        tenantId: 't1',
        role: 'approver',
        tenantName: 'サンプル精工株式会社',
      }),
    ).toEqual({
      uid: 'u1',
      displayName: '佐藤 花子',
      role: 'approver',
      tenantId: 't1',
      tenantName: 'サンプル精工株式会社',
    });
  });

  it('表示名が無ければメールアドレスを、会社名のクレームが無ければ空を使う', () => {
    expect(
      sessionFromClaims({ ...user, displayName: null }, { tenantId: 't1', role: 'viewer' }),
    ).toMatchObject({
      displayName: 'sato@example.com',
      tenantName: '',
    });
  });

  it.each([
    {},
    { tenantId: 't1' },
    { role: 'admin' },
    { tenantId: '', role: 'admin' },
    { tenantId: 't1', role: 'owner' },
    { tenantId: 1, role: 'admin' },
  ])('クレームが欠けているか正しくなければ null (%o)', (claims) => {
    expect(sessionFromClaims(user, claims)).toBeNull();
  });
});

describe('signInErrorOf (ログインの失敗を、画面の文に分ける)', () => {
  it.each([
    ['auth/invalid-credential', 'invalid-credential'],
    ['auth/wrong-password', 'invalid-credential'],
    ['auth/user-not-found', 'invalid-credential'],
    ['auth/invalid-email', 'invalid-credential'],
    ['auth/user-disabled', 'disabled'],
    ['auth/too-many-requests', 'too-many-requests'],
    ['auth/network-request-failed', 'network'],
    ['auth/internal-error', 'unknown'],
  ])('%s は %s', (code, expected) => {
    expect(signInErrorOf({ code })).toBe(expected);
  });

  it('code を持たない失敗は unknown', () => {
    expect(signInErrorOf(new Error('x'))).toBe('unknown');
  });
});
