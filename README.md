<p align="center">
  <img src="chronoiris365/static/logo.svg" alt="ChronoIris365 logo" width="110">
</p>

# ChronoIris365

**See the Present. Remember the Past.**

![Version](https://img.shields.io/badge/version-0.3.0-blue) ![License](https://img.shields.io/badge/license-MIT-green) ![Python](https://img.shields.io/badge/Python-3.11%2B-blue) ![Platform](https://img.shields.io/badge/platform-Linux-lightgrey)

ChronoIris365は，カメラやPC画面を継続的に観察し，映像とAIによる認識結果を時刻付きの記憶として蓄積する，常時稼働型の視覚認識・視覚記憶システムです．

VLM（Vision-Language Model）を用いて現在の状況や変化を認識し，過去の出来事を自然言語で検索できます．外部AIエージェントにはMCPを通じて視覚情報を提供し．

[FusionVRM](https://github.com/takago/FusionVRM) の外部視覚システムとしての利用を想定していますが，単独でも動作します．

## 主な機能

- 複数のUSBカメラ，ネットワークカメラ，PC画面，動画ファイルからの映像入力．
- OpenAI互換APIを利用した継続的な映像認識（MP4または複数JPEG）．
- 映像ソースごとにVLMや認識プロファイルを指定．
- 時刻付きの認識結果，画像，動画の保存・検索・再生・再認識．
- 全文検索とオプションのEmbeddingによる意味検索．
- MCP・REST APIによる外部アプリケーションとの連携．
- WebUIによる稼働状況の確認と設定管理．
- 利用者別APIキーと映像ソース単位のアクセス制御（Private / Shared / Common）．
- 遠隔地から映像を送信する軽量Client．

## システム構成

```mermaid
flowchart TD
    A[USB / RTSP / PC画面] --> S[ChronoIris365 Server]
    B[遠隔PC / カメラ] --> C[軽量Client / FFmpeg]
    C -->|SRT / RTP 等| S
    S <-->|OpenAI互換API| V[VLM]
    S <--> D[(SQLite / 画像 / 動画)]
    W[WebUI] <--> S
    G[OpenAI-Compat-Gateway] <-->|MCP| S
    F[FusionVRM / 外部AI] <--> G
```

ServerはPython，FastAPI，SQLite，FFmpegを中心に構成しています．Server本体にGPU，CUDA，OpenCV，NumPyは必要ありません．VLMの推論は別途用意したAPIサーバで実行します．

## 動作環境

| 項目 | 要件 |
| --- | --- |
| Server | Linux（Linux Mint 22.3 / Ubuntu系を想定） |
| Python | Server 3.11以降，Client 3.9以降 |
| FFmpeg | libx264対応．6.1系を互換性の基準とする |
| VLM | 動画または複数画像入力に対応するOpenAI互換API |
| WebUI | Server: 8766，Client: 8767（既定値） |

## インストール

```bash
sudo apt update
sudo apt install -y git python3 python3-venv ffmpeg

git clone https://github.com/takago/ChronoIris365.git
cd ChronoIris365
./install.sh --server
```

### デモモード

カメラやVLMを用意する前に試すことができます．

```bash
.venv/bin/python -m chronoiris365 --demo
```

ブラウザで <http://127.0.0.1:8766/> を開きます．デモでは模擬映像・模擬認識結果を使用します．通常運用のデータとは分離されています．

### 通常起動

```bash
.venv/bin/python -m chronoiris365
```

WebUIの「設定」からVLM接続先と映像ソースを登録します．初期状態では意図しない撮影を防ぐためカメラは無効です．

1. 「VLM接続」でAPI URL（末尾 `/v1`），APIキー，モデルを設定します．
2. 入力形式を `video` または `images` に設定し，「反映」→「すべて保存」を押します．接続確認でモデル一覧を取得できます．
3. 「映像ソース」でカメラURI（例：`/dev/video0`），VLM，プロファイルを設定し，有効化して保存します．
4. ライブ画面で映像と認識結果を確認します．

### リモートアクセス

通常モードの設定ファイル `~/.config/chronoiris365/config.toml` の既存項目を編集します．管理者用トークンは `openssl rand -hex 32` などで生成してください．

```toml
host = "0.0.0.0"
port = 8766
access_token = "ここに生成した管理者用トークンを設定"
```

再起動後，`http://SERVER:8766/` に接続します．HTTP Basic認証のユーザ名は `chronoiris365`，パスワードは管理者用トークンです．一般利用者のキーはWebUIから発行できます．HTTPは暗号化されないため，本格運用ではHTTPSまたはVPNを利用してください．

リモートからデモを利用する場合は，通常設定とは別にトークンを指定します．

```bash
CHRONOIRIS365_TOKEN="$(openssl rand -hex 32)"
printf '%s\n' "$CHRONOIRIS365_TOKEN"
export CHRONOIRIS365_TOKEN
.venv/bin/python -m chronoiris365 --demo --host 0.0.0.0
```

### systemdによる常駐運用

手動起動を停止してから実行します．

```bash
./install.sh --server --service
sudo loginctl enable-linger "$USER"
systemctl --user status chronoiris365-server
```

```bash
# 再起動
systemctl --user restart chronoiris365-server
# 停止
systemctl --user stop chronoiris365-server
# ログ確認
journalctl --user -u chronoiris365-server -f
```

### Clientの利用（オプション）

映像送信元のLinux PCで以下を実行します．

```bash
./install.sh --client
python3 client/chronoiris365_client.py
```

WebUIは <http://127.0.0.1:8767/> です．例えばSRTでは，Clientを `srt://SERVER:9001?mode=caller`，Serverのnetwork入力を `srt://0.0.0.0:9001?mode=listener` に設定します．ネットワーク映像の暗号化・送信元制限は別途設定してください．専用Clientを使わずFFmpegから直接送信することもできます．常駐化には `./install.sh --client --service` を使用します．

## AIエージェントとの連携

| インターフェース | URL |
| --- | --- |
| WebUI | `http://SERVER:8766/` |
| REST API | `http://SERVER:8766/api/` |
| MCP | `http://SERVER:8766/mcp` |

MCPはStreamable HTTPに対応し，`list_sources`，`get_current_scene`，`get_current_image`，`get_current_video`，`get_scene_at`，`search_memory`，`observe_scene`，`reanalyze_period` などを提供します．利用者APIキーで閲覧可能なソースが制限されます．

## プライバシーと運用上の注意

映像ソースの公開範囲は既定でPrivateです．ただしServer管理者，OS管理者，接続先VLMから映像を隠す機能ではありません．ライブ専用モードも完全な無痕跡を保証するものではありません．撮影対象者への説明・同意，保存期間，ネットワークの保護に配慮してください．VLMの認識結果は誤りを含む可能性があり，安全装置や運転制御には使用できません．

## 詳細ドキュメント

- [設定・運用・APIリファレンス（日本語）](docs/guide.md)
- [MIT License](LICENSE)

## 開発状況

v0.3.0は開発版です．模擬映像・模擬VLMによる自動テスト，アクセス制御，保存・検索，systemd定義の検証を実施しています．実カメラ・実VLMとの互換性，長期間の耐久性，実用的な認識精度は引き続き検証が必要です．

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest -q tests
```

不具合報告や改善提案はGitHub Issuesへお願いします．ログや設定を添付する場合はAPIキー，個人情報，プライベート映像を除去してください．

## 関連プロジェクト

- [FusionVRM](https://github.com/takago/FusionVRM)：VRMアバターとのリアルタイム対話システム．
- [OpenAI-Compat-Gateway](https://github.com/takago/OpenAI-Compat-Gateway)：OpenAI互換APIを統合するゲートウェイ．

## ライセンス

MIT License．詳細は [LICENSE](LICENSE) を参照してください．依存ライブラリ，FFmpeg，接続先AIモデルなどにはそれぞれのライセンスが適用されます．

## HTTPS接続とCA証明書（v0.2.4以降）

VLM・モデル一覧取得・EmbeddingのHTTPS通信では，既定でLinuxの `/etc/ssl/certs/ca-certificates.crt` を使用します．ローカルCAがシステムに登録済みなら，通常は追加の環境変数設定は不要です．`SSL_CERT_FILE` または `SSL_CERT_DIR` が設定されている場合はHTTPXの環境変数処理を優先します．システムCAバンドルが存在しない場合はHTTPX標準の証明書検証に戻ります．証明書検証は既定で有効です．既存の接続先別 `verify_tls` 設定は維持しています．

独自CAを信頼するには，信頼できるCA証明書を `/usr/local/share/ca-certificates/` に配置し，`sudo update-ca-certificates` を実行してください．既存のsystemdの `SSL_CERT_FILE` 指定はそのままでも動作します．

## VLM推論設定・簡易テスト（v0.2.7）

設定 → VLM接続 → 編集で Reasoning Effort（Auto / None / Low / Medium / High）と Max Tokens（32〜2048，既定384）を指定できます．Autoでは reasoning_effort を送信しません．Noneでは `"reasoning_effort": "none"` を明示的に送信します．対応状況は接続先モデルに依存します．旧追加JSONの reasoning_effort より選択欄が優先されます．モデルによっては推論トークンも上限に含まれます．

編集画面の接続・簡易推論テストでは，保存前の設定でモデル一覧，テキスト，合成JPEG画像，選択中の入力形式による合成動画（MP4または時系列JPEG 6枚）を試せます．応答時間，HTTP状態，回答，Thinking（返される場合），usage，終了理由を表示します．画像テストは単一JPEGであり，連続認識の負荷測定ではありません．テスト結果は視覚記憶に保存されません．管理者専用です．

### v0.2.6 修正

既存のVLM設定に reasoning_effort が含まれない場合も編集画面に選択欄を表示します．Autoを初期値とします．

### v0.2.7 修正

Reasoning EffortにNoneを追加しました．Auto（無指定）とNone（明示指定）は異なる設定です．

### v0.2.8 修正

動画認識テストはVLMの入力形式に従い，本番と共通の映像入力生成処理を使用します．複数JPEGの場合は2 FPSで6枚，MP4の場合は3秒間の合成動画を送信します．結果に実際の入力形式，JPEG枚数，Base64化前のメディア容量，送信した推論レベル・最大出力トークン数を表示します．

### v0.2.9 — MCPメディア連携と設定画面の改善

- MCPで返す動画・画像URLをHMAC-SHA256で署名（既定300秒，0で無効）．有効なURLは追加のAuthorizationヘッダなしで取得可能．既存のBearer認証による取得も引き続き利用可能．
- 署名付きの保存動画はHTTP Range（シーク）とHEADに対応．署名付きメディアのみ，指定オリジンへのCORS応答を許可．設定の「一般・ネットワーク」で外部公開URL，署名URL有効期限，メディアCORS許可オリジンを設定する．
- 設定画面のスライドスイッチ，ID自動生成，保存忘れの警告・保存ボタンの強調を追加．既存の映像ソースの一覧スイッチは開始・停止設定だけを即時保存する．実際のFFmpeg停止・起動は非同期．新規ソースは全体保存後に稼働する．
- 新規設定のStationary認識FPSは1．既存のプロファイルは上書きしない．

署名URLは期限内にURLを知る第三者も利用できるため，APIキーと同様に慎重に扱うこと．HTTPSを使用し，プロキシ・クライアント・LLM等のログへ署名付きURLを記録しないようにする．サーバ再起動，利用者キー・アクセス権限・有効期限設定の変更で発行済み署名URLは失効する．すでにダウンロードしたデータや送信開始済みの応答は取り消せない．現在映像のURLは取得時のライブ映像を返す．詳細は [運用ガイド](docs/guide.md) を参照．

### v0.3.0 — 視覚記憶機能への集中

Webhook・イベント通知用SSE・自然言語による監視条件と関連API/UIを削除しました．MCPの通信形式としてのSSE，映像中の変化の認識，保存済み視覚記憶は維持します．旧設定の通知項目は無視され，設定保存時に除去されます．旧DBのイベント関連テーブルは削除せず残しますが，新規記録・参照は行いません．
