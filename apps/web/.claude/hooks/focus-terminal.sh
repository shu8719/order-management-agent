#!/bin/sh
# ステップの終わりに、開いたままのブラウザの前へ、このセッションを動かすアプリ (ターミナルやエディタ) を出す。
# macOS がアプリに渡す __CFBundleIdentifier で、そのアプリを前面に出す。
set -eu
app=${__CFBundleIdentifier:?このセッションを動かすアプリが分からない}
open -b "$app"
