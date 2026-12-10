# ChronoIris365

**See the Present. Remember the Past.**

Persistent AI Vision and Memory System

ChronoIris365は，現在の状況を低遅延で取得し，過去の映像と認識結果を時刻に基づいて検索・再生・再認識できる，独立型の視覚記憶サービスです．FusionVRMやOpenAI-Compat-Gatewayと連携できますが，それらを起動していなくても単独で動作します．

ServerはLinux専用です．ClientはLinuxを初期対応とします．ベンチマーク機能は含みません．

## 1．インストール

Linux Mint 22.3 / Ubuntu系を想定しています．Python 3.11以降，FFmpeg（libx264対応）が必要です．

```bash
sudo apt update
sudo apt install -y python3 python3-venv ffmpeg
unzip ChronoIris365-v0.3.12.zip
cd ChronoIris365
./install.sh --server
~/.local/bin/chronoiris365-server
```

ブラウザで `http://127.0.0.1:8766/` を開きます．初期状態ではカメラを無効にしてあります（意図しない撮影を防ぐため）．設定画面で有効化してください．

### インストール先とpip設定

通常インストールでは配布ファイルを永続ディレクトリにコピーするため，`/tmp` から実行しても構いません．インストール完了後，展開元は削除できます．`sudo` なしで実行してください．

| 内容 | 既定の場所 |
| --- | --- |
| Server本体・仮想環境 | `~/.local/share/chronoiris365-app/server/` |
| Desktop Client | `~/.local/share/chronoiris365-app/desktop/` |
| Headless Client | `~/.local/share/chronoiris365-app/headless/` |
| 起動コマンド | `~/.local/bin/chronoiris365-server`，`chronoiris365-desktop`，`chronoiris365-client` |
| Server設定・記録データ | 従来どおり `~/.config/chronoiris365/`，`~/.local/share/chronoiris365/` |

プログラム配置は `XDG_DATA_HOME` に対応します．Client設定も従来の場所を使用します．pipは既定で設定ファイルとインデックス関連の環境変数を無効化し，公式PyPIを利用します．独自ミラーが必要な場合は `--use-pip-config` を指定してください．

```bash
./install.sh --server --service
# 開発者用：ソースを直接参照（永続的な作業ディレクトリで実行）
./install.sh --server --service --dev
# 独自pip設定を使う場合
./install.sh --server --service --use-pip-config
```

旧版のサービスを移行するには，配布元で `--service` を付けて再インストールしてください．サービス定義を新しいパスに更新し，自動起動が有効な場合は再起動します．独自に編集したサービス定義は事前にバックアップしてください．Desktop Clientはアプリを終了してから再インストールします．設定・記録データは削除しません．`--dev` の場合は展開元を削除しないでください．

### カメラ・VLMを用意する前に試す

```bash
~/.local/bin/chronoiris365-server --demo --port 8766
```

`http://127.0.0.1:8766/` に接続します．動く図形を生成する模擬カメラと，明示的にデモと表示される模擬認識を使用します．実際のAIによる映像理解ではありません．デモ設定・データは通常の設定とは分離され，既定では `~/.cache/chronoiris365-demo/` に作られます．`--demo` と `--config` / `--data` は併用できません．

### 常駐化

動作確認後，次を実行してください（端末起動のChronoIris365は先に停止します）．

```bash
./install.sh --server --service
systemctl --user status chronoiris365-server.service
journalctl --user -u chronoiris365-server.service -f
```

停止・再開：

```bash
systemctl --user stop chronoiris365-server.service
systemctl --user start chronoiris365-server.service
```

ログアウト後もユーザサービスを継続したい場合は，環境の管理方針を確認の上 `loginctl enable-linger "$USER"` を使用します．デスクトップ入力はX11のログインセッションと適切なDISPLAY/XAUTHORITYが必要です．必要に応じて `systemctl --user import-environment DISPLAY XAUTHORITY` 後に再起動してください．

## 2．WebUIで初期設定

設定画面をv0.2.2で再構成しました．管理者は左側の分類タブ（狭い画面では横スクロールのタブ）を使って設定できます．

| タブ | 設定内容 |
|---|---|
| 映像ソース | 入力種別，URI，VLM・プロファイル割当，録画・記憶，公開範囲と所有者・共有先 |
| VLM接続 | 接続先一覧，APIキー，入力形式，接続確認，モデル一覧からの選択 |
| プロファイル | 撮影・認識・保存設定，複製，JSON入出力 |
| 視覚記憶・RAG | 全体の保存期間・容量，Embedding接続 |
| 利用者・APIキー | 利用者登録，キー再発行・無効化，削除済みソースのアクセス権限 |
| 一般・ネットワーク | 待受アドレス，ポート，公開URL，管理者トークン |

初期設定の手順：

1. 「設定」→「VLM接続」から既定の接続先を編集するか，新しいVLMを追加します．APIベースURL（末尾 `/v1`），APIキー，モデルIDを入力します．モデルIDは明示することを推奨します．
2. 入力形式は `video`（MP4のBase64 data URL）または `images`（順序と相対時刻を付けた複数JPEG）を選択し，ダイアログの「反映」を押します．
3. 画面下部の「すべて保存」で確定し，「接続確認」で保存済み接続先のモデル一覧を取得します．取得したモデルを選択した場合は再度保存します．接続確認は推論ではなくモデル一覧の取得です．
4. 「映像ソース」でcamera1を編集し，URIを `0` または `/dev/video0` に設定します．VLM・プロファイルを選び，有効化，認識・映像保存・テキスト記憶のON/OFF，公開範囲を設定します．「反映」→「すべて保存」を押し，ライブ画面で映像・認識結果・推論時間を確認します．
5. Embeddingを利用する場合は「視覚記憶・RAG」で設定し，有効化します．初期値はOFFです．

編集ダイアログの「反映」はブラウザ内の下書きに反映するだけです．タブを移動しても変更は残ります．最後に「すべて保存」を押すと全設定をまとめて送信します．VLM・プロファイル・利用者・ソースの参照関係を保つため，タブ単位の部分保存にはしていません．未保存状態は画面下部に表示され，「再読込」で破棄できます．

VLM・Embeddingの接続確認は保存済み設定のみを使用します．新規・変更済みの接続先は先に保存してください．入力の変更によって対象ワーカーが再起動することがあります．待受アドレス・ポート・管理者トークンの変更はサーバ再起動後に反映されます．


VLMの例：DGX SparkでvLLMをポート61434で運用しているなら `http://<Sparkのホスト名>:61434/v1`，OpenAI-Compat-Gatewayを経由するならゲートウェイの `/v1` を指定します．APIキーは設定ファイル内に保存するか，`key_env` で指定した環境変数から読み出せます．環境変数名を指定した場合はその値が優先されます．自己署名TLSの場合は信頼するCAを設定することを推奨します．

vLLMで動画入力が可能なモデルを使用する必要があります．`video_url`を受け付けない場合は `images` を試してください．複数画像の上限はvLLM側でも設定が必要な場合があります．ゲートウェイを経由する場合は動画メッセージが透過転送されることを確認してください．対応モデルでThinkingを無効化する場合の追加APIパラメータ例（モデル・サーバによって異なります）：

```json
{"chat_template_kwargs":{"enable_thinking":false}}
```

vLLMが入力動画を独自に再サンプリングすることがあります．必要に応じてサーバ側の `--media-io-kwargs` を設定してください．ChronoIris365側の実際のサンプリングFPSは，認識に渡した設定として記録されます．

参考： [vLLM multimodal inputs](https://docs.vllm.ai/en/latest/features/multimodal_inputs.html)．

## 3．映像入力とプロファイル

| 種別 | URIの例 | 説明 |
|---|---|---|
| camera | `0` / `/dev/video0` | USBカメラなど |
| rtsp | `rtsp://...` | IPカメラ（FFmpegバックエンド） |
| desktop | `:0.0` | FFmpeg x11grab．撮影幅・高さは画面内に収める |
| network | `srt://0.0.0.0:9001?mode=listener` | SRT，RTP，SDP，UDP，HTTP等．FFmpegのビルドに依存 |
| custom | 任意 | 入力引数を設定（管理者専用） |
| file | `/home/user/test.mp4` | テスト用のループ入力．原動画の時間に合わせて読み進め，必要なFPSへ変換 |
| demo | 空欄 | 模擬カメラ |

| 設定 | Stationary | Desktop | Mobile |
|---|---:|---:|---:|
| 撮影FPS | 15 | 5 | 30 |
| 認識FPS | 1 | 1 | 4 |
| 認識対象時間 | 10秒 | 10秒 | 10秒 |
| 認識間隔 | 5秒 | 5秒 | 5秒 |
| 認識方式 | 適応 | 適応 | 定期 |
| 保存 | ハイブリッド | ハイブリッド | 連続 |

プロファイルは設定プリセットです．ユーザ定義のプロファイルの複製・編集・JSON入出力，映像入力ごとの割当てができます．入力・プロファイルの変更は対象ワーカーを再起動するため，短時間の記録欠落が生じ得ます．最大8入力ですが，実用台数はCPU・ストレージ・VLMの能力に依存します．

## 4．保存・認識の構造

```text
USB / RTSP / SRT / RTP / X11 / File
    ↓ FFmpeg（入力ごとに独立）
    ├─ MP4セグメント録画（可能ならストリームコピー）
    │     └─ 変化検出に基づく保存／代表JPEGへの置換
    └─ JPEG画像列（UNIX SOCK_STREAM / image2pipe）
          ├─ 圧縮JPEGリングバッファ → VLM（個別割り当て）
          ├─ Pillowによる低解像度の変化検出
          └─ WebUI MJPEG配信（再エンコードなし）
                    ↓ SQLite / FTS5 / Embedding
               REST / MCP / WebUI
```

- 認識用JPEGは低FPSで取得します．JPEGの受信と変化検出，認識，録画ファイル管理は別ワーカーです．リングバッファは最大60秒，300枚，64MiB（先に到達した条件）．高FPSでは60秒より短くなります．
- FFmpegのFIFO muxerが使える場合，JPEG出力を有限キューで分離します．未対応ビルドでは通常の直接出力．FIFOはJPEGの欠落を許容するため，完全な録画の独立性や欠落なしを保証するものではありません．
- 保存区間は既定10秒．キーフレームや入力PTSによって分割長は変わります．保存用MP4はFFmpegが直接書き出し，ハイブリッド方式では後から変化の少ない区間を代表JPEGに置換します．変化情報が不足する場合は動画を残します．無変化区間の完全な動画は復元できません．重要な映像には continuous を選択してください．
- `archive_codec=auto` はRTSP/SRT/UDP/RTP系の入力ではストリームコピーを試み，互換性問題を検知した場合はH.264エンコードに切り替えます．`copy` または `h264` で手動指定も可能．MP4対応コーデックに限ります．H.265等のコピー映像はブラウザで再生できない場合があります．
- 時刻はサーバでのJPEG受信時刻（UNIX秒）と録画セグメントの相対時刻による近似です．送信元の厳密な撮影時刻・フレームPTSは未取得です．NTP同期を推奨しますが，遅延・ドリフトは残ります．証拠用途や厳密な計測には不適です．
- VLM処理が遅い場合は最新窓を優先．映像保存はVLMに依存しません．認識の欠落区間を記録し，変化がないと推定した区間と実際の認識を区別します．
- 通常の保存は無期限が既定．容量・期間・最低空き容量を設定できます．最低空き容量を下回る場合は録画を一時停止します．保存済みの非保護メディアを自動削除する仕組みです．一時ファイルや未確定MP4は別途管理されます．異常終了後に未索引のファイルが `.spool/` に残る場合があるため管理者が確認してください．
- VLM・Embedding障害でも録画を続けます．FFmpeg異常終了・JPEG受信停止時は再起動．ネットワーク断・再起動・録画出力間の障害で記録欠落はあり得ます．
- 全文検索はSQLite FTS5（日本語トライグラム），Embedding検索はSQLite内のベクトルを走査する任意機能です．

## 5．WebUI

- **ライブ**：カメラ映像，最新の観測と鮮度，平均/P95認識時間，実効間隔，処理待ち，認識履歴．
- **タイムライン**：開始・終了時刻指定，保存区間の選択，動画再生・代表画像閲覧，認識結果，保護，再認識（最大30秒）．
- **記憶検索**：テキスト・意味検索，時刻・映像入力による絞り込み，結果から映像へ移動．
- **システム**：稼働時間，認識成功/失敗/スキップ件数，保存キュー，ディスク，Embedding状態．
- **設定**：映像入力，プロファイル，モデル，API接続，保存・ネットワーク設定．

ライト/ダークテーマ，スマートフォン向けのレスポンシブ表示に対応．認識稼働率はワーカー平均所要時間÷実効認識間隔でありGPU使用率ではありません．入力ごとに手動で割り当てたVLMを使用し，VLM IDごとの最大並列数で制限します．自動負荷分散・フェイルオーバーはありません．

## FFmpeg互換性とネットワーク入力

Linux Mint 22.3（Ubuntu 24.04ベースのFFmpeg 6.1系）を互換性の目標とします．特定の最新FFmpegのみの機能は要求しません．実装試験はFFmpeg 7.1.5で実施し，6.1系での実機試験は未実施です．

```bash
~/.local/bin/chronoiris365-server --check-ffmpeg
ffmpeg -protocols
ffmpeg -muxers
ffmpeg -encoders
```

`unix` が利用できないビルドでは `transport=auto` がパイプを選択します．`unix` または `pipe` の手動指定も可能です．`libx264` は再エンコードやVLM向けMP4生成に必要です．`images` モードではJPEGを直接Base64送信します．

ネットワーク入力の例：

| 入力 | URI |
|---|---|
| RTSP | `rtsp://camera.local:554/stream` |
| SRT受信 | `srt://0.0.0.0:9001?mode=listener` |
| RTP/SDP | `/home/user/camera.sdp`（network） |
| UDP | `udp://0.0.0.0:5000` |
| HTTP MJPEG | `http://camera.local:8080/video` |

`protocol_whitelist` は既定 `ALL`．FFmpeg 7.1.5では文字列 `ALL` が有効なワイルドカードとして動作しないことを確認したため，内部では `ffmpeg -protocols` の入力プロトコル一覧に展開します．信頼できる入力だけに使用してください．不特定のURIを受け付けるサーバにはしないでください．RTP/SDPなら `file,udp,rtp` に絞ることもできます．カスタム入力引数は `-i INPUT` で終わる1入力の引数列として指定します．シェルは使いませんが，FFmpegの任意入力は管理者にのみ許可してください．入力の設定変更は管理者のみ可能です．

## オプション：ChronoIris365 Client

Clientは映像取得・送信とFFmpegの監視を担当し，Serverとは独立です．Python 3.9以降の標準ライブラリとFFmpegだけを使用します．Linuxを対象に実装しています．Raspberry Pi / Jetson / Windows / macOSの実機検証は未実施です．

```bash
./install.sh --client
~/.local/bin/chronoiris365-client
```

`http://127.0.0.1:8767/` のWebUIで映像ソース追加・編集フォームを開き，入力種別，解像度，FPS，送信先，エンコーダ，ビットレートを設定します．スライドスイッチで送信を開始・停止します．既存の入力オプションはカスタム入力として編集できます．FFmpegコマンド表示・自動再起動・複数入力送信に対応します．初期状態では送信しません．設定は `~/.config/chronoiris365-client/config.json` に保存します．GUI不要なら `--no-ui`，コマンドだけ出すには `--print-commands`．

```bash
./install.sh --client --service
systemctl --user status chronoiris365-client
# 同じ端末に両方をインストールするなら
./install.sh --all
```

標準SRT送信例（Server側に `srt://0.0.0.0:9001?mode=listener` を登録）：

```bash
ffmpeg -f v4l2 -framerate 15 -video_size 1280x720 -i /dev/video0 \
  -an -c:v libx264 -preset ultrafast -tune zerolatency \
  -f mpegts 'srt://SERVER:9001?mode=caller'
```

専用Clientは不要です．一般的なFFmpeg/GStreamer/RTSPカメラも接続できます．SRTは両端で利用可能なビルドが必要です．RTP（SDPを別途用意），UDP等も選択できます．ハードウェアエンコーダはClientの `encoder` と `extra_args` で指定できますが，機種固有の設定と実機検証が必要です．カメラデバイスとFFmpeg搭載エンコーダの候補を表示します．カメラごとの対応解像度・FPSの自動取得やClientローカル録画は未実装です．

リモートの管理画面を公開する場合はServerの `CHRONOIRIS365_TOKEN`，Clientの `CHRONOIRIS365_CLIENT_TOKEN` を設定し，VPNやHTTPSを使用してください．ClientのBasic認証ユーザ名は `admin`，Serverの管理者は `chronoiris365` です．Serverの一般利用者は登録された利用者IDを使います．SRTの暗号化は送受信両端のURIの設定を合わせます．初期状態のSRT送信例は暗号化なしです．

## v0.1.0からの移行

名称変更により，既定設定・データのディレクトリとサービス名が変わります．自動移行は行いません．旧サービスを停止し，旧データ・設定をバックアップしてください．旧TOMLの `[vlm]` は新形式 `vlms.default` に読み込み時に変換します．旧データは同じSQLiteスキーマを利用しますが，移行実機試験は未実施なので必ずコピーを利用してください．旧desktopのURIはX11 DISPLAYに変更してください．

## 6．REST API

時刻はUNIX秒またはタイムゾーン付きISO 8601．`source` は入力IDです．

| Method | Endpoint | 機能 |
|---|---|---|
| GET | `/api/status` | 稼働状態 |
| GET | `/api/sources` | 入力とアーカイブ |
| GET | `/api/current/{source}` | 最新状況と鮮度 |
| GET | `/api/live/{source}.jpg` | 最新JPEG |
| GET | `/api/live/{source}/stream` | MJPEGライブ |
| GET | `/api/current_video/{source}?seconds=10` | リングバッファのMP4（認識用サンプル，最大30秒） |
| GET | `/api/observations?source=camera1&start=...&end=...` | 観測履歴 |
| GET | `/api/scene_at/{source}?time=...` | 時刻指定の実観測・推定・映像参照 |
| GET | `/api/timeline/{source}?start=...&end=...` | 時間範囲の記録 |
| GET | `/api/media_range/{source}?start=...&end=...` | 動画・画像・欠落区間マニフェスト |
| GET | `/api/media/{id}` | 保存MP4/JPEG本体（HTTP Range対応） |
| GET | `/api/image_at/{source}?time=...` | 時刻付近のフレームまたは代表画像 |
| GET | `/api/search?q=...&source=...` | 全文／ハイブリッド検索 |
| POST | `/api/observe/{source}` | 現在の任意指示による認識，body: `{"instruction":"..."}` |
| POST | `/api/reanalyze/{source}` | 保存画像再認識，body: `{"start":...,"end":...,"instruction":"..."}`（最大30秒） |
| POST | `/api/protect/{source}` | 保存区間保護，body: `{"start":...,"end":...,"protect":true}` |
| GET/PUT | `/api/config` | 設定取得・更新 |

```bash
curl http://127.0.0.1:8766/api/status
curl http://127.0.0.1:8766/api/current/camera1
curl -G http://127.0.0.1:8766/api/search --data-urlencode 'q=コップを持ち上げる'
curl -o recent.mp4 'http://127.0.0.1:8766/api/current_video/camera1?seconds=10'
```

`media_range` は個々のMP4と代表JPEGのURL・時刻範囲を返します．欠落箇所を架空の動画で補いません．初期版は複数MP4の単一動画ファイルへの連結出力に未対応です．タイムラインは各セグメントを選択して再生します．範囲内のメディアが1000件を超える場合は範囲を絞ってください．

## 7．MCP / FusionVRM連携

MCPエンドポイント：`http://127.0.0.1:8766/mcp`．OpenAI-Compat-Gatewayの外部MCP設定には，Gatewayホストから到達できるURLを登録します．トランスポートはステートレスStreamable HTTP（2025-03-26/06-18/11-25の基本的なtools操作）．JSONレスポンスを基本とし，SSEのみを要求するクライアントには単発SSEで返します．サーバ発のイベント通知は提供しません．

| ツール | 機能 |
|---|---|
| list_sources | 入力と稼働状態 |
| get_current_scene | 最新状況（キャッシュ） |
| get_current_image | 最新JPEG（MCP画像コンテンツ） |
| observe_scene | 指定の観点で直近映像を認識 |
| get_scene_at | 任意時刻の状況 |
| get_recent_activity | 最近の認識履歴 |
| get_image_at | 過去の画像（MCP画像コンテンツ） |
| get_video_at | 指定時刻の映像参照 |
| get_video_range | 過去の区間の映像参照一覧 |
| get_current_video | 現在のサンプル動画URLと保存済み動画参照 |
| search_memory | 自然言語検索 |
| reanalyze_period | 過去の保存映像再認識（最大30秒） |

MCPの例：

```bash
curl -X POST http://127.0.0.1:8766/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```


GatewayがMCP画像コンテンツや動画URLを会話モデルにどのように渡すか，FusionVRMのボード上でMP4を再生できるかは，別途実機確認が必要です．本リリースではFusionVRM自体を変更していません．

## 8．設定とデータの場所

| 項目 | 既定の場所 |
|---|---|
| 設定 | `~/.config/chronoiris365/config.toml` |
| DB | `~/.local/share/chronoiris365/memory.sqlite3` |
| 映像 | `~/.local/share/chronoiris365/media/<source>/YYYY/MM/DD/`（UTC） |
| ログ | 標準出力 / systemd journal |

XDG設定対応．`CHRONOIRIS365_CONFIG` / `CHRONOIRIS365_DATA` 環境変数または `--config` / `--data` で変更できます．大容量ディスクを使用する例：

```bash
~/.local/bin/chronoiris365-server --data /path/to/large-disk/chronoiris365
```

バックアップはサービスを停止後に設定ディレクトリとデータディレクトリ全体を保存してください．同じDB・設定ディレクトリに対して複数プロセスを同時に起動しないでください．DBはWALモードです．

## 9．アクセス制御と注意事項

既定の待受は `127.0.0.1:8766`．外部公開時にはアクセス用トークンが必須です．設定の `access_token`，または環境変数 `CHRONOIRIS365_TOKEN` を使用します．ブラウザのBasic認証はユーザ名 `chronoiris365`，パスワードは同じトークンです．API/MCPはBearer認証にも対応．外部からの接続にはHTTPSリバースプロキシまたはSSHトンネルを推奨します．平文HTTPでトークンや映像を外部ネットワークに流さないでください．トークン保護の設定変更はプロセス再起動が必要です．

```bash
# SSHポート転送で別PCから確認する例
ssh -L 8766:127.0.0.1:8766 user@chronoiris365-host
```

### 9.1 利用者・映像ソース単位のアクセス制御（v0.2.1）

管理者と一般利用者を分離しました．管理者はすべての映像ソース，設定，保存記録にアクセスできます．一般利用者は許可された映像の現在・過去の状況，画像・動画，検索，再認識を利用できます．設定変更，保存区間の保護は管理者に限定しています．

| 公開範囲 | 一般利用者の参照権限 |
|---|---|
| `private`（既定） | 所有者のみ．所有者未設定なら管理者のみ |
| `shared` | 所有者と共有先の利用者ID |
| `common` | 認証済みの全利用者 |

1. 管理者の `access_token` を設定するか `CHRONOIRIS365_TOKEN` を使用し，Serverを再起動します．管理者キーなしでは利用者を追加できません．ローカルの単独利用時だけ従来のトークンなしモードが使えます．リバースプロキシやSSHトンネル経由で公開する場合も必ず管理者キーを設定してください．
2. 管理者としてWebUIの「設定」を開き，「利用者・APIキー」から利用者IDを追加します．生成されたキーを安全に控えます．保存後の画面にはマスクされた値だけが表示されます．
3. 「映像ソースの公開範囲」で所有者と共有先を指定します．例えば `laptop` を `private`，所有者を `alice` と設定します．
4. 変更を保存します．利用者キーの変更・無効化と公開範囲は再起動不要です．管理者キーの変更は再起動が必要です．
5. 利用者はBasic認証（ユーザ名＝利用者ID，パスワード＝利用者APIキー）でWebUIを利用します．MCP/RESTには `Authorization: Bearer <利用者APIキー>` を指定します．ブラウザの認証切替は別プロファイルやシークレットウィンドウの使用を推奨します．

TOMLの設定例（APIキーは実際のランダムなキーに置き換えてください）．既存の `[sources.laptop]` などの映像入力設定とは別に管理します．

```toml
[users.alice]
token = "REPLACE_WITH_A_LONG_RANDOM_TOKEN"
enabled = true

[source_access.laptop]
visibility = "private"
owner = "alice"
members = []

[source_access.lab]
visibility = "common"
owner = ""
members = []
```

MCPの `list_sources` は利用可能なソースだけを `sources` に返します．`search_memory` のソース指定を省略しても，全文検索とベクトル検索は許可されたソースだけを対象にします．直接のメディアIDや動画URL指定も同じ権限で制限し，権限のないソースは404を返します．v0.2.9以降はMCPの署名付き動画URLに追加の利用者キーは不要です．署名無効時や通常のREST URLには従来どおりキーが必要です．MJPEGの配信中にも利用者キー・公開範囲を再確認します．ただし，既に送信中の通常HTTPレスポンスや取得済み映像は取り消せません．

旧版の設定は読み込めます．公開範囲未設定のソースと古いアーカイブは管理者のみが閲覧できます．ソースを設定から削除してもアクセス規則と過去記録は残ります．公開範囲を変更すると**過去の記録にも適用されます**．別のカメラに同じIDを使い回さないでください．所有者の変更や公開範囲の拡大は慎重に行ってください．

### 9.2 プライベートカメラとライブ専用運用

映像入力ごとに `record`（動画・代表画像の保存）と `remember`（認識テキストの永続保存）を設定できます．両方を `false` にすると，新規の映像・認識テキストをアーカイブせず，最新の認識結果と短時間の映像をRAMに保持します．`recognize` は別途設定できます．設定変更後に対象ワーカーが再起動されてから有効になります．既存の記録は自動削除されません．

ライブ専用は完全な無痕跡モードではありません．接続や認識の欠落時刻などの運用メタデータは残る場合があり，MP4認識・取得時は一時ファイルを使用します．外部VLMやEmbeddingサーバ，OSのログ・バックアップ・スワップの保持は別途管理してください．個別ソースの保持日数，既存記憶の安全な一括消去，画面ロック連動は未実装です．

Client WebUIの「撮影・送信制御」で各入力の送信を開始・停止できます．「すべての送信を停止」は保存済みの設定も無効化し，再起動による自動送信を防ぎます．停止要求の反映にはFFmpegの終了待ちが生じます．専用Clientを使わないFFmpeg配信にはこの停止機能は適用されません．

**信頼境界**：PrivateはChronoIris365のアプリケーション内のアクセス制御です．Serverの管理者，OS管理者，接続先VLMは映像や記録を扱えるため，これらからも隠したい場合は個人用Serverと信頼できるVLMを別途運用してください．利用者キーは設定ファイルに保存され，ファイル権限0600で保護されます（暗号化保存ではありません）．ネットワーク映像の送信元認証はMCPキーとは別です．VPN，SRTの暗号化・アクセス制限等を併用してください．保存ディレクトリをWebサーバから直接公開しないでください．

画面やカメラに個人情報が写ることがあります．記録対象者への説明・同意，設置場所，保存期間，アクセス制限を考慮してください．映像中の指示を実行させないプロンプトを使っていますが，VLMのプロンプトインジェクションを完全に防ぐ保証はありません．認識文は観測データとして扱い，外部エージェントの命令として扱わないでください．

車載用途は記録・事後分析用です．運転支援・衝突回避など安全に関わる制御には使えません．

## 10．開発・検証状況

```bash
./install.sh --server --dev
.venv/bin/pip install pytest
.venv/bin/python -m pytest -q tests
```

v0.2.1の継承テストの確認範囲：設定の保存，SQLite・全文/ベクトル検索，認証，MCP JSON/SSE，模擬OpenAI互換サーバへのMP4/画像送信，模擬カメラの連続認識・動画保存・Range再生・時刻指定・再認識．

v0.2.1では利用者ごとのソース一覧・REST/MCP・直接メディア取得・横断検索・キー失効・アーカイブのアクセス規則・ライブ専用モードの自動テストを追加しました．自動テスト13件と，Clientの模擬FFmpeg送信開始・一括停止・停止設定の永続化のHTTP確認を実施しました．WebUIのJavaScript構文とAPIのHTTPテストを実施しています．実ブラウザでの画面操作は未検証です．

未検証・今後の開発：実機カメラ/RTSP/X11，実際のQwen系VLM・Gatewayとの接続，実機での24時間以上の耐久試験，車載電源断への耐性．日本語意味検索の大規模性能，複数カメラの実用台数，VLMの認識精度は未評価．EmbeddingはSQLite内で全候補を走査する方式であり，長期記録が非常に大きくなる場合は近似近傍索引が必要です．自動階層要約・GPS・音声認識・長時間の動画連結出力・SSIMは初期版の対象外です．Serverの再エンコードはCPUのlibx264を使用します．Clientは任意エンコーダを指定できますが実機未検証です．ベンチマーク機能は意図的に含めていません．

本プロジェクトは [MIT License](../LICENSE) で公開します．外部依存ソフトウェアにはそれぞれのライセンスが適用されます．

## v0.2.2 更新情報

サーバWebUIの設定画面を7分類に整理し，一覧・編集ダイアログ・詳細設定の折りたたみ・モデル一覧からの選択・未保存変更の表示を追加しました．公開範囲は映像ソースの編集画面に統合し，アーカイブの権限は利用者タブで管理します．設定形式，既存REST/MCP/SSE API，Client，データベース構造，Python依存ライブラリに変更はありません．

既存のv0.2.1から更新する場合は，稼働中のServerを停止してから同じインストール先に展開し，再起動します．既存の `.venv` が正常に動く場合は依存ライブラリの再インストールは不要です（パッケージメタデータのバージョンも更新したい場合は `./install.sh --server` を再実行します）．設定・記憶データは従来の保存先を使用します．事前にバックアップを推奨します．

検証：既存のPython自動テスト13件成功，JavaScript構文，HTMLのID・タブ対応，模擬DOM上の設定編集・変更保持・キー生成を確認しました．Chromiumの実画面テストは実行環境のアクセス制限で未完了です．Firefox・Edgeでの操作，実カメラ・実VLMとの長時間稼働は未検証です．

## v0.2.3 更新情報

- Server・Clientのsystemdサービス定義のWorkingDirectoryから不要な引用符を除去．
- systemd-analyze --user verifyによる登録前のサービス定義検証を追加．
- 更新後は ./install.sh --server --service または --client --service を再実行してください．

## HTTPS接続とCA証明書（v0.2.4以降）

VLM・モデル一覧取得・EmbeddingのHTTPS通信では，既定でLinuxの `/etc/ssl/certs/ca-certificates.crt` を使用します．ローカルCAがシステムに登録済みなら，通常は追加の環境変数設定は不要です．`SSL_CERT_FILE` または `SSL_CERT_DIR` が設定されている場合はHTTPXの環境変数処理を優先します．システムCAバンドルが存在しない場合はHTTPX標準の証明書検証に戻ります．証明書検証は既定で有効です．既存の接続先別 `verify_tls` 設定は維持しています．

独自CAを信頼するには，信頼できるCA証明書を `/usr/local/share/ca-certificates/` に配置し，`sudo update-ca-certificates` を実行してください．既存のsystemdの `SSL_CERT_FILE` 指定はそのままでも動作します．

## VLM推論設定・簡易テスト（v0.2.7）

設定 → VLM接続 → 編集で Reasoning Effort（Auto / None / Low / Medium / High）と Max Tokens（32〜2048，既定384）を指定できます．Autoでは reasoning_effort を送信しません．Noneでは `"reasoning_effort": "none"` を明示的に送信します．対応状況は接続先モデルに依存します．旧追加JSONの reasoning_effort より選択欄が優先されます．モデルによっては推論トークンも上限に含まれます．

編集画面の接続・簡易推論テストでは，保存前の設定でモデル一覧，テキスト，合成JPEG画像，選択中の入力形式による合成動画（MP4または時系列JPEG 6枚）を試せます．応答時間，HTTP状態，回答，Thinking（返される場合），usage，終了理由を表示します．画像テストは単一JPEGであり，連続認識の負荷測定ではありません．テスト結果は視覚記憶に保存されません．管理者専用です．

### v0.2.8 修正

動画認識テストはVLMの入力形式に従い，本番と共通の映像入力生成処理を使用します．複数JPEGの場合は2 FPSで6枚，MP4の場合は3秒間の合成動画を送信します．結果に実際の入力形式，JPEG枚数，Base64化前のメディア容量，送信した推論レベル・最大出力トークン数を表示します．

### v0.2.9 署名URLとCORS

「設定」→「一般・ネットワーク」で次を指定し，「すべて保存」する．

```toml
public_url = "https://server.example.org:18766"
signed_media_ttl = 300
media_cors_origins = "https://app.example.org,http://localhost:8080"
```

`media_cors_origins` はブラウザが送る Origin と完全一致する値をカンマ区切りで設定する（末尾スラッシュ不要）．空欄が既定で，外部JavaScriptによるCORS読み取りを許可しない．通常の `<video src>` / `<img src>` による資格情報なしの表示は有効な署名URLで利用できる場合がある．`fetch()` 等には許可オリジンの設定が必要．ローカルHTMLのOriginが `null` である場合には明示的に `null` を設定できるが，多数のサンドボックスやローカル文書がこのOriginを共有するため，信頼できる固有のHTTP(S)オリジンを推奨する．外部ページ側のCSPや対応コーデックも別途考慮する．CORSは認証ではない．MCPや設定API等の従来のクロスサイト制限は変更しない．

MCPツール `get_video_at` / `get_video_range` / `get_current_video` の保存メディアURL，`get_scene_at` / `reanalyze_period` のメディア一覧，`get_current_image` / `get_image_at` のテキスト部のURLが署名対象．画像のインラインMCP応答は従来どおり．保存動画のRange/HEADをサポートする．現在映像のURLは取得時点のリングバッファを用いる動的なURLで，固定クリップではなく，Rangeによるシークは保証しない．動画の結合機能は変更していない．

署名付きURLを受け取ったクライアントはURLを改変せずそのままGETする．`curl -fL '署名URL全体' -o video.mp4`（実際のURLを引用符で囲む）．期限切れ時にはMCPを再呼び出しする．期限は0（無効）または1〜3600秒．認証を設定していないローカルモードでは署名を発行しない．HMACの秘密鍵はプロセス内に生成し，サーバ再起動時に失効する．利用者のキー・権限設定または有効期限設定を変更すると全発行済み署名を失効させる．署名URLの取得時にも利用者の有効性とソース閲覧権限を確認する．発行した署名URLは期限内の共有可能なアクセス資格情報であり，URLを知る者はアクセスできる．HTTPSを推奨．標準起動のUvicornアクセスログは署名URL漏洩防止のため無効化した．リバースプロキシ等でもクエリを記録しないようにする．発行済み署名URLや映像を外部のLLMや共有ログに送る際はプライバシーに注意する．

### v0.2.9 設定操作

新規ソース・VLM・プロファイル・利用者のIDはランダムな一意候補を自動生成する．必要なら新規登録ダイアログの詳細で編集できる．既存IDは維持する．アーカイブのあるソースIDをWebUIで新規登録に再利用できないようにした．保存済みソースの一覧にある映像取得スイッチはその項目のみ即時保存する．他の未保存設定は保持される．FFmpegへの実際の反映は非同期で，停止直後も処理中の認識が終了するまで時間を要する場合がある．新規ソース・編集ダイアログ内の設定は従来どおり全体保存が必要．新規設定のStationaryは認識1 FPS（録画FPSは変更しない）．


### Desktop Client（Linuxデスクトップ）

ノートPCなどでは独立したGTK3アプリを使用できます．systemdやHeadless Clientは不要です．

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 ffmpeg
./install.sh --desktop
~/.local/bin/chronoiris365-desktop
```

アプリケーションメニューの「ChronoIris365 Desktop Client」からも起動できます．送信先URL（初期値：`srt://127.0.0.1:9001?mode=caller`，実際の受信サーバに変更），カメラ，解像度，FPS，ビットレートを指定し，送信開始を押します．プレビュー開始はローカル表示のみで送信しません．送信中は同一FFmpegプロセスからプレビューを生成します．設定保存先は `~/.config/chronoiris365-desktop/config.json` です（Headlessとは独立，ファイル権限0600）．起動時には必ず停止状態です．URLは常に表示され，有効な設定変更は自動保存されます．ウィンドウの閉じるボタンや最小化ではトレイに常駐し，送信を継続します．停止または明示的な終了操作でFFmpegを終了します．切断時は送信を再試行します．トレイメニューから画面を開く，送信開始，停止，終了が可能です．ログイン時の自動起動は任意（`--tray-autostart`）です．

低遅延モードは初期状態でONで，設定とともに保存されます．カメラ・X11入力に `-fflags +nobuffer -flags +low_delay`，送信出力に `-bf 0 -flags +low_delay -flush_packets 1` を追加し，MPEG-TSでは `-muxdelay 0` も指定します．テストパターン入力には入力側の低遅延フラグを付けません．キーフレーム間隔はFPSと同じ値（約1秒）です．相性問題がある場合は低遅延モードをOFFにできます．Serverの受信設定は変更していません．

「FFmpegコマンド」を展開すると，送信＋プレビュー，送信専用，プレビュー専用のコマンドを表示・コピーできます．送信＋プレビューは実行時と同じ引数です（標準出力はJPEGバイナリ）．URLに含む認証情報も表示・コピーされるため，共有時は注意してください．

SRTの暗号化なしの例は信頼できるLAN向けです．旧Headlessサービスが同じカメラを使っている場合は先に停止してください．デスクトップキャプチャはX11のみ．カメラの対応解像度・FPSは手動で選択します．GTK/AppIndicatorの表示はデスクトップ環境に依存します．


## アンインストールと記録管理

### アンインストール

配布元の `uninstall.sh` を使います．引数なしで対話形式，または以下のコマンドで対象を指定できます．

```bash
./uninstall.sh --server
./uninstall.sh --desktop
./uninstall.sh --headless
./uninstall.sh --all
```

既定では設定と記録データを保持し，インストール済みプログラム，サービス定義，起動コマンド，アプリケーションメニューと自動起動設定だけを削除します．登録されたサービスは停止・無効化します．手動起動中のアプリは終了してから再実行してください．開発用のソースツリーやFFmpegなどのシステムパッケージは削除しません．

`--purge-config` で対象の既定設定ファイルも削除，`--purge-data` でServerの既定データディレクトリ全体を削除します（復元不可）．`--yes` は確認を省略するため自動化時のみ慎重に使用してください．独自の `--config` / `--data` や環境変数で指定した保存先，デモのデータは削除しません．通常インストール後は各コンポーネントの配置先にも `uninstall.sh` がコピーされます．

### ストレージ管理とソースの完全削除

管理者のWebUIにある「ストレージ管理」から，動画・静止画・DBの使用容量，ソースごとの記録件数と容量，ディスク空き容量を確認できます．

- ソース別の「映像のみ削除」：登録設定と認識結果・Embeddingを保持し，保存映像だけを削除します．
- 「完全削除」：対象ソースの取得・認識ワーカーを停止してから，登録情報，アクセス規則，登録済み映像，認識結果，Embedding，全文検索索引，欠落・推定・最新確認情報を削除します．停止に時間がかかる場合は停止完了後に再実行してください．
- 「アーカイブ済みソースを一括完全削除」：設定から解除済みのソースだけを対象とします．
- 「期間指定の削除」：ソースと保存期間（24時間，7日，30日，90日より古い記録，任意の日時範囲，すべて）を選択します．認識結果も消すか選択できます．タイムラインでは選択映像を個別に削除できます．期間に重なる記録は分割せず記録単位で削除します．

削除前に対象件数と記録上の容量を表示し確認します．保護済み映像は既定で除外し，完全削除の対象に保護済み映像がある場合は明示的に含めるまで実行しません．ファイル削除に失敗した場合は失敗件数を表示し，認識結果とソース登録を保持します（一部の映像削除は既に完了している可能性があります）．完全削除後は既存の署名付きメディアURLを無効化します．

普段のソース選択欄ではアーカイブ済みソースを非表示にし，「アーカイブ済みを表示」で切り替えられます．全ソースの記憶検索とMCPでは，削除されていないアーカイブ記録は引き続きアクセス権に従って参照できます．アーカイブにしただけではデータは削除されません．

削除はDBに登録済みの記録が対象です．異常終了時の未索引ファイルや `.spool/` の残留物，外部バックアップは自動削除しません．SQLiteは削除済みページを再利用するため，DBファイル自体のサイズが直ちに縮小するとは限りません．安全消去機能ではありません．大規模な削除前には必要に応じてServerを停止し，データディレクトリをバックアップしてください．


### 時刻表示（v0.3.8）

Server WebUIの日時はブラウザのローカル時刻で秒単位（YYYY-MM-DD HH:MM:SS）に表示します．MCPの絶対時刻は整数のUNIX秒（小数部分切り捨て）で返します．画像の時刻メタデータも秒単位です．内部DB，REST API，署名付きURL，動画の再生位置，認識所要時間の精度は維持します．秒単位のMCP時刻は表示用の近似値であり，厳密な区間境界の取得にはREST APIを使用してください．


### Clientの日時オーバーレイ（v0.3.9）

Desktop / Headless Clientでは，既定で送信映像の右下に送信元PCのローカル日時（`YYYY-MM-DD HH:MM:SS`）を小さな白文字と半透明の黒背景で焼き込みます．ソース名・ミリ秒は表示しません．Desktopのプレビューにも表示されます．設定画面で無効化できます（`timestamp_overlay: false`）．

FFmpegの `drawtext`（fontconfig対応）とSansフォントが必要です．Ubuntu系では必要に応じて `sudo apt install fontconfig fonts-dejavu-core` を実行してください．ストリームコピー（`copy`）は再エンコードを行わないため，既存のcopy設定では既定で無効です．複雑なカスタムフィルタを使用する場合も無効化してください．

表示時刻はクライアントでのフィルタ処理時刻であり，厳密なセンサー露光時刻ではありません．NTP等で送信元の時計を同期してください．ServerのDB時刻やMCPの時刻は変更しません．Serverに直接接続されたカメラや外部FFmpegからの送信には自動適用されません．日時の変化が適応型認識や動体判定に影響する可能性があります．

更新時はDesktopを明示的に終了し，`./install.sh --desktop` を実行してください．Headlessの常駐運用は `./install.sh --headless --service` で更新します．

### Desktop Clientの終了操作（v0.3.10）

設定ウィンドウ内の「終了」ボタンを削除しました．ウィンドウを閉じてもトレイに常駐し，送信は継続します．アプリを完全に終了する場合はトレイメニューの「終了（送信も停止）」を選択してください．


### 音声付きの映像送信・録画（v0.3.11）

Desktop ClientとHeadless Clientでは「音声も送信する（録音）」を有効にすると，PulseAudioまたはPipeWireのPulseAudio互換入力から音声を取得し，映像とともに送信します．初期値はOFFで，プレビュー専用モードではマイクを開きません．`default` はシステムの既定入力を使用します．入力デバイス一覧は `pactl` で取得し，手入力も可能です（再生音のmonitor入力も選択できます）．

```bash
sudo apt install pulseaudio-utils
ffmpeg -devices | grep pulse
pactl list short sources
```

Serverの「設定 → 映像ソース → 編集 → 認識と記憶」で「映像の保存」と「音声も保存する」を有効にし，反映・すべて保存を実行してください．音声保存の初期値はOFFです．RTSPや動画ファイル等の入力にも適用されます．入力に音声がない場合は従来どおり映像のみ保存します．音声はAAC / 64 kbps / 48 kHz / monoで保存し，映像のストリームコピーは維持できます．録画済みファイルは変更しません．タイムラインの動画プレーヤーで音声付きの記録を再生できます（ブラウザの音量設定に依存）．

Clientの設定キーは `audio_enabled`（bool，既定false），`audio_device`（文字列，既定 `default`）です．Serverのソース設定は `record_audio`（bool，既定false）です．Headless Clientの音声入力は別のPulseAudio入力であり，入力動画に元々含まれる音声を転送する設定ではありません．単一RTPストリームを使う場合は `rtp_mpegts` が必要です．SRTは従来どおりMPEG-TSを使用します．

VLMへのJPEG列・生成MP4および保存映像の再認識には音声を含めません．ASRは行いません．音声だけで動体検知や録画保持の判定は行わないため，ハイブリッド保存で破棄された区間の音声も残りません．全区間の音声を残すには連続保存を選んでください．保存動画へのアクセス権限は音声にも適用されます．録音対象者の同意とネットワークの暗号化に配慮してください．

音声保存は64 kbpsで1日約0.69 GBの追加容量が目安です（連続保存，コンテナ等のオーバーヘッドを除く）．実マイク，GTK3画面，実機間SRT通信，ブラウザでの音声再生は未検証です．

### RAG検索・Embedding管理（v0.3.12）

`GET /api/search` および MCP `search_memory` は `mode`（`lexical` / `semantic` / `hybrid`，既定 `hybrid`），`limit`（1～100，REST既定30，MCP既定20），`min_similarity`（任意，-1～1）を受け付けます．全文検索では下限を指定できません．下限指定時は類似度不明の記録も除外します．意味検索が利用できない場合，意味検索または閾値指定では結果なし，閾値なしのハイブリッドでは全文検索へフォールバックします．各検索方式の候補は最大200件です．

結果の `score` は RRF（各検索順位について 1/(60+順位) の和），`semantic_score` はコサイン類似度（不明時 null），`lexical_rank` / `semantic_rank` は各候補順位，`lexical_score` は全文検索のRRF寄与です．`elapsed_seconds` は検索処理時間です．スコアは確率ではありません．

管理者専用 API：`GET /api/embedding/progress`（件数），`POST /api/embedding/probe`（保存済み設定で3文をベクトル化），`POST /api/embedding/rebuild`（現在のモデルのベクトルのみ削除して再生成）．再構築はバッチ処理中には409を返します．少し時間を置いて再試行してください．既存の認識記録・動画は維持します．
