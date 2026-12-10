<p align="center">
  <img src="chronoiris365/static/logo.svg" alt="ChronoIris365" width="120">
</p>

# ChronoIris365

**See the Present. Remember the Past.**

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Linux](https://img.shields.io/badge/Platform-Linux-lightgrey)
![Python](https://img.shields.io/badge/Python-3.11%2B-blue)

ChronoIris365は，AIエージェントに**持続的な視覚と検索可能な視覚記憶を提供するサーバ**です．カメラやPC画面などの映像をVLM（Vision-Language Model）で継続的に認識し，画像・動画・認識テキストを時刻情報とともに蓄積します．

一般的な画像認識APIが入力された画像について回答するのに対し，ChronoIris365は問い合わせがない間も映像を認識し続けます．AIエージェントはMCP（Model Context Protocol）を通じて，現在の状況だけでなく，過去に観察した出来事を検索し，必要に応じて当時の映像を再分析できます．

## 特徴

- **常時稼働型の映像認識**：複数の映像ソースを独立して取得し，動画または時系列のJPEG画像をVLMで認識します．
- **視覚記憶**：認識テキスト，画像，動画を時系列で保存し，時刻指定・全文検索・オプションのEmbeddingによる意味検索で参照できます．
- **過去映像の再認識**：保存された映像を新たな指示や観点で分析できます．
- **MCP / REST API**：特定のAIエージェントに依存せず，外部から視覚情報を取得できます．期限付き署名URLで保存映像を他のアプリケーションに提示できます．
- **効率的な映像処理**：録画とVLM入力のフレームレートを分離し，可能な場合はストリームコピーで録画します．変化の少ない区間を代表画像に置き換える保存方式も選択できます．
- **柔軟なVLM構成**：OpenAI互換APIを使用し，映像ソースごとにVLM接続先や認識プロファイルを指定できます．
- **WebUI**：ライブ映像，認識結果，タイムライン，記憶検索，稼働状況，設定をブラウザで管理できます．
- **アクセス制御**：利用者別APIキー，映像ソース単位の公開範囲，録画・テキスト保存の個別設定に対応します．

## システム構成

```mermaid
flowchart LR
    A[USBカメラ / RTSP] --> S
    B[PC画面 / 動画ファイル / URL] --> S
    C[遠隔カメラ / PC] --> D[Client または FFmpeg]
    D -->|SRT / RTP| S
    subgraph S[ChronoIris365 Server]
        E[FFmpeg 映像取得] --> R[録画・代表画像]
        E --> J[認識用画像列]
        J --> M[認識処理]
        M --> DB[(視覚記憶)]
        R --> DB
    end
    M <-->|OpenAI互換API| V[VLMサーバ]
    DB <--> W[WebUI]
    DB <-->|MCP / REST API| L[AIエージェント]
```

Server本体はPython，FastAPI，SQLite，FFmpegを中心に構成されています．GPU，CUDA，OpenCV，NumPyはServer本体には不要です．VLMの推論は別途用意したAPIサーバで実行します．

## 動作環境

| 項目 | 要件 |
| --- | --- |
| Server | Linux（Ubuntu系・Linux Mintなど） |
| Python | Server 3.11以降，Client 3.9以降 |
| FFmpeg | libx264対応．6.1系を互換性の基準とします |
| VLM | 動画または複数画像入力に対応するOpenAI互換API |
| WebUI | Server: 8766 / Client: 8767（既定値） |

## クイックスタート

### 1. インストール

Ubuntu系Linuxの場合：

```bash
sudo apt update
sudo apt install -y git python3 python3-venv ffmpeg

git clone https://github.com/takago/ChronoIris365.git
cd ChronoIris365
./install.sh --server
```

引数なしで `./install.sh` を端末から実行すると，Server / Desktop Client / Headless Client / Allの選択とsystemd登録を対話的に行えます．自動化では `--server`，`--desktop`，`--headless`，`--all` と `--service`（Desktop単体には不要） を指定します．

### 2. デモを試す

カメラやVLMを用意せずにWebUIと視覚記憶の基本動作を確認できます．

```bash
.venv/bin/python -m chronoiris365 --demo
```

ブラウザで <http://127.0.0.1:8766/> を開いてください．デモは模擬映像・模擬認識結果を使用し，通常運用のデータとは分離されます．終了は `Ctrl+C` です．

### 3. 実際の映像を認識する

```bash
.venv/bin/python -m chronoiris365
```

WebUIの「設定」で次の操作を行います．

1. 「VLM接続」でAPIベースURL（例：`http://vlm-server:8000/v1`），APIキー，モデルIDを登録します．入力形式は接続先に合わせて動画（MP4）または複数画像（JPEG）を選びます．
2. 簡易推論テストで接続と認識を確認します．Reasoning EffortやMax Tokensも調整できます．
3. 「映像ソース」で入力種別，URI，VLM，プロファイルを指定し，映像取得・認識を有効にします．
4. 編集ダイアログの「反映」と設定画面の「すべて保存」を押し，ライブ画面で結果を確認します．

初期状態ではカメラは無効です．実際のVLMを利用するには通常モードで起動してください．

## 映像入力

| 入力種別 | URIの例 |
| --- | --- |
| Camera | `/dev/video0` |
| RTSP | `rtsp://camera.example.local/stream` |
| Desktop（X11） | `:0.0` |
| Network（SRT） | `srt://0.0.0.0:9001?mode=listener` |
| Network（RTP / SDP） | `/home/user/camera.sdp` |
| Network（HTTP / HTTPS） | `https://example.org/video.mp4` |
| File（ループ再生） | `/home/user/sample.mp4` |
| Demo | 模擬映像 |

利用可能なプロトコルはFFmpegのビルドに依存します．最大8映像ソースを登録でき，実用的な同時処理数はVLMの性能や認識設定に依存します．

### 認識プロファイル

| 項目 | Stationary | Desktop | Mobile |
| --- | ---: | ---: | ---: |
| 用途 | 固定カメラ | PC画面 | 移動・車載カメラ |
| 撮影FPS（設定値） | 15 | 5 | 30 |
| VLM入力FPS | 1 | 1 | 4 |
| 認識対象時間 | 10秒 | 10秒 | 10秒 |
| 認識間隔 | 5秒 | 5秒 | 5秒 |
| 認識方式 | 適応 | 適応 | 定期 |
| 保存方式 | ハイブリッド | ハイブリッド | 連続 |

プロファイルは用途に応じて編集・追加できます．VLM入力FPSを下げても，録画映像のFPSを同じ値まで下げる必要はありません．実際の録画FPSは入力や録画方式に依存します．

### 遠隔PCからの映像送信

専用Clientは軽量な映像送信プログラムです．送信元のLinux PCで次のコマンドを実行します．

```bash
./install.sh --client
python3 client/chronoiris365_client.py
```

Client WebUIは <http://127.0.0.1:8767/> です．「映像ソース追加」で入力種別，カメラ，解像度，FPS，送信先，エンコーダ，ビットレートを指定します．保存後，スライドスイッチで送信を開始します．新規ソースは停止状態です．一覧で送信状態，実効FPS，ビットレート，再接続回数，FFmpegログを確認できます．既存のカスタム入力は詳細設定で編集できます．エンコーダ一覧はFFmpegのビルド情報であり，ハードウェア動作を保証するものではありません．

専用Clientを使用せず，FFmpegから直接送信することもできます．例えばServer側にNetwork入力 `srt://0.0.0.0:9001?mode=listener` を登録し，保存・有効化した後，送信元で次を実行します．

```bash
ffmpeg -f v4l2 -framerate 10 -video_size 1280x720 -i /dev/video0 \
  -an -c:v libx264 -preset ultrafast -tune zerolatency \
  -pix_fmt yuv420p -g 20 -f mpegts 'srt://SERVER:9001?mode=caller'
```

`SERVER` はServerのホスト名またはIPアドレスに置き換えてください．カメラが対応する解像度・FPSを使用し，必要なUDPポートを許可します．この例は暗号化なしのため，信頼できるネットワークでのみ使用してください．

## 視覚記憶とストレージ

認識結果と映像には時刻情報が付与され，タイムラインから画像・動画と認識テキストを確認できます．認識処理が遅い場合は最新の認識窓を優先します．

保存方式は連続録画，ハイブリッド保存，録画なしから選択できます．ハイブリッド保存では変化の少ない動画区間を代表JPEGに置き換えます．削除された区間の完全な動画は復元できません．

保存期間，最大メディア容量，ディスクの最小空き容量を設定でき，条件に応じて古い非保護メディアを自動削除します．認識テキストやEmbeddingを含むデータベース自体の容量管理は別途必要です．

## MCPによるAIエージェントとの連携

| 項目 | 設定 |
| --- | --- |
| MCP URL | `http://SERVER:8766/mcp` |
| Transport | Streamable HTTP |
| 認証 | `Authorization: Bearer API_KEY`（認証設定時） |

MCPクライアントから直接接続するか，MCP対応のゲートウェイを経由して利用します．REST APIも利用できます．

| MCPツール | 機能 |
| --- | --- |
| `list_sources` | 利用可能な映像ソースと稼働状態 |
| `get_current_scene` | 最新の認識結果 |
| `get_current_image` | 現在の画像 |
| `get_current_video` | 直近のサンプル動画と保存動画の参照 |
| `observe_scene` | 指定した観点で直近映像を認識 |
| `get_scene_at` | 指定時刻の認識結果 |
| `get_image_at` | 指定時刻の画像 |
| `get_video_at` | 指定時刻の保存動画の参照 |
| `get_video_range` | 指定時間範囲の保存動画一覧 |
| `get_recent_activity` | 最近の認識履歴 |
| `search_memory` | 視覚記憶の検索 |
| `reanalyze_period` | 保存映像の再認識（最大30秒） |

例えば，MCP対応のAIエージェントに「今，何が見えますか？」「5分前は何をしていましたか？」「先ほど人が入室した場面を探してください」といった問い合わせができます．

認証済みのMCP呼び出しで返すメディアURLには，既定で300秒間有効な署名を付与します．追加の認証ヘッダなしで取得でき，保存動画はHTTP Rangeによるシークに対応します．期限切れの場合はMCPを再呼び出ししてください．署名URLはアクセス資格情報として扱い，第三者やログへの漏洩に注意してください．

## サーバの運用

### リモートアクセス

通常起動で生成される `~/.config/chronoiris365/config.toml` の次の項目を編集し，Serverを再起動します．管理者トークンは `openssl rand -hex 32` などで生成します．

```toml
host = "0.0.0.0"
port = 8766
access_token = "生成した管理者用トークン"
```

ブラウザで `http://SERVER:8766/` を開きます．管理者のBasic認証ユーザ名は `chronoiris365`，パスワードは設定したトークンです．本格運用ではHTTPSリバースプロキシまたはVPNを使用してください．HTTPSで公開する場合は `public_url` に外部公開URLを指定できます．

### systemdによる常駐運用

手動起動を停止してから，インストール先で実行します．

```bash
./install.sh --server --service
sudo loginctl enable-linger "$USER"
```

```bash
systemctl --user status chronoiris365-server
systemctl --user restart chronoiris365-server
systemctl --user stop chronoiris365-server
journalctl --user -u chronoiris365-server -f
```

Clientも `./install.sh --client --service` でユーザサービスとして登録できます．

### Desktop Client（Linuxデスクトップ）

ノートPCなどでは独立したGTK3アプリを使用できます．systemdやHeadless Clientは不要です．

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 ffmpeg
./install.sh --desktop
/usr/bin/python3 client/chronoiris365_desktop.py
```

アプリケーションメニューの「ChronoIris365 Desktop Client」からも起動できます．送信先URL（初期値：`srt://127.0.0.1:9001?mode=caller`，実際の受信サーバに変更），カメラ，解像度，FPS，ビットレートを指定し，送信開始を押します．プレビュー開始はローカル表示のみで送信しません．送信中は同一FFmpegプロセスからプレビューを生成します．設定保存先は `~/.config/chronoiris365-desktop/config.json` です（Headlessとは独立，ファイル権限0600）．起動時には必ず停止状態です．URLは常に表示され，有効な設定変更は自動保存されます．ウィンドウの閉じるボタンや最小化ではトレイに常駐し，送信を継続します．停止または明示的な終了操作でFFmpegを終了します．切断時は送信を再試行します．トレイメニューから画面を開く，送信開始，停止，終了が可能です．ログイン時の自動起動は任意（`--tray-autostart`）です．

低遅延モードは初期状態でONで，設定とともに保存されます．カメラ・X11入力に `-fflags +nobuffer -flags +low_delay`，送信出力に `-bf 0 -flags +low_delay -flush_packets 1` を追加し，MPEG-TSでは `-muxdelay 0` も指定します．テストパターン入力には入力側の低遅延フラグを付けません．キーフレーム間隔はFPSと同じ値（約1秒）です．相性問題がある場合は低遅延モードをOFFにできます．Serverの受信設定は変更していません．

「FFmpegコマンド」を展開すると，送信＋プレビュー，送信専用，プレビュー専用のコマンドを表示・コピーできます．送信＋プレビューは実行時と同じ引数です（標準出力はJPEGバイナリ）．URLに含む認証情報も表示・コピーされるため，共有時は注意してください．

SRTの暗号化なしの例は信頼できるLAN向けです．旧Headlessサービスが同じカメラを使っている場合は先に停止してください．デスクトップキャプチャはX11のみ．カメラの対応解像度・FPSは手動で選択します．GTK/AppIndicatorの表示はデスクトップ環境に依存します．


### プライバシーとセキュリティ

映像ソースの公開範囲をPrivate（所有者と管理者），Shared（指定利用者にも許可），Common（認証済み利用者）から選択できます．録画と認識テキストの保存を両方無効にしたライブ専用運用も可能です．

これらのアクセス制御はServer管理者・OS管理者・接続先VLMから映像を隠すものではありません．撮影対象者のプライバシー，保存期間，ネットワークの暗号化，APIキーの管理に配慮してください．映像内の文字や認識結果は外部AIへの命令ではなく観測データとして扱ってください．

## ドキュメント

- [設定・運用・APIリファレンス](docs/guide.md)
- [不具合報告・改善提案](https://github.com/takago/ChronoIris365/issues)

ChronoIris365は24時間365日の稼働を目標とする開発中のソフトウェアです．VLMの認識には誤りや遅延があり，映像欠落や記録時刻のずれも生じ得ます．長期耐久性は検証途上であり，安全装置・運転制御・厳密な計測には使用しないでください．

## 関連プロジェクト

- [FusionVRM](https://github.com/takago/FusionVRM) — VRMアバターとのリアルタイム対話システム．ChronoIris365を外部視覚システムとして利用する連携先の一例です．
- [OpenAI-Compat-Gateway](https://github.com/takago/OpenAI-Compat-Gateway) — OpenAI互換APIを統合するゲートウェイ．

## ライセンス

[MIT License](LICENSE)．依存ライブラリ，FFmpeg，接続先AIモデルにはそれぞれのライセンスが適用されます．
