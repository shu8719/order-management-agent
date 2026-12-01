# juhacchu-ai

Firebase（Firestore・Hosting）と Python のバックエンドで動く、AI を使った業務支援アプリのモノレポです。詳しい設計は [設計書](docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md) にあります。

## 前提

- Node.js 26
- pnpm 12
- Python 3.13
- uv
- Docker
- firebase-tools

## 検査

```sh
make check
```

ルートの `Makefile` の `check` は、バックエンド・Web・ルール・契約の検査をまとめて実行します。
