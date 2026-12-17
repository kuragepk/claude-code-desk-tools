# claude-code-desk-tools

Claude Codeを長く動かすときに使っている、小さなPythonの道具です。どのファイルも単独で使えます。

| ファイル | すること |
|---|---|
| `settings_layers.py` | Claude Codeの設定ファイルの重なりと、重複した許可ルールを表示する |
| `compact_stats.py` | 会話の圧縮が起きた回数とトークン数を、月ごとに数える |
| `append_line.py` | 複数のプロセスから、1つのファイルへ行を失わずに追記する |
| `long_run.py` | PIDを使ったロックと、Windowsのスリープの抑止 |
| `ja_spacing_strings.py` | コードやJSONの文字列の中で、日本語と半角英数字の間の空白を詰める |

## 使い方

```
python settings_layers.py --root C:\src\app
python compact_stats.py --since 2026-01-01
python ja_spacing_strings.py strings.json --line-regex '"ja": "' --check
```

```python
import pathlib, append_line, long_run
append_line.append(pathlib.Path("log.md"), "1行")
long_run.keep_awake()
```

必要なファイルだけをコピーするか、まとめて入れます。Python 3.9以降で動き、追加のパッケージは要りません。

## 注意

- 主にWindowsで使っています。ほかのOSでは試していません。
- `compact_stats.py` は会話の記録の形式に、`settings_layers.py` は設定の形式に依存します。どちらも変わることがあります。
- 許可ルールの重複の判定は目安です。
- Anthropicの公式の道具ではありません。

## ライセンス

Apache License 2.0
