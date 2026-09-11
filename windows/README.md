# 手元カメラ — Windows 受信アプリ

iOS アプリ「手元カメラ」の映像を、同じ Wi-Fi 上の Windows PC で受け取るアプリです。Windows 11 で動作します。

## これは必須ではありません

**手元カメラは、このアプリが無くても使えます。** iPhone に表示されるアドレス
（`http://192.168.○.○:8080`）を PC のブラウザで開けば、それだけで手元の映像が出ます。
インストールも設定も要りません。**まずはブラウザで試してください。**

このアプリを使う利点は次の2つです。どちらも要らなければ、入れる必要はありません。

- **QR コードで接続できる**。iPhone 側の「パソコンのQRを読む」はこのアプリが出す QR を読みます
- **RTSP（H.264）で受け取るので、帯域と iPhone の消費電力を抑えられる**。
  ブラウザ経路（MJPEG）は 30fps で 30〜60 Mbps 使います

iOS 側は QR 対応版（1.0 以降）が必要です。IP 入力と自動発見による接続は、それ以前の版でも使えます。

## 起動・インストール

**現在このリポジトリで配っているのはソースだけです。** 実行ファイル入りの ZIP はまだ用意していません
（ビルドに Windows 実機が要るため）。当面は Python から起動してください。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r windows/requirements.txt
.venv\Scripts\python.exe windows/app.py
```

Python 3.12 で確認しています。

将来 ZIP を配る場合は、展開して `Install-HandCam.cmd` を実行する形になります。管理者権限は要求せず、
`%LOCALAPPDATA%\Programs\HandCam` にコピーしてユーザーのスタートメニューへ登録します。
インストールせず `HandCam/HandCam.exe` を直接起動することもできます。
その形であれば Python、Bonjour、VLC の別途インストールは不要です。

## QRで接続

PC で「QRで接続」を押し、iPhone の手元カメラで「パソコンのQRを読む」を押して画面に映します。
QR には接続先の IPv4・ポート・使い捨てのトークンだけが入っています。インターネットは経由しません。

## iPhoneとの接続

1. iPhoneとPCを同じWi-Fi/LANに接続し、iPhoneで手元カメラを前面に開きます。
2. 起動時に `_handcam._tcp.local.` を探し、1台なら自動接続します。複数なら一覧から選びます。
3. 見つからない場合はiPhoneに表示されたIPv4を入力して接続します。
4. Zoomでこのウィンドウを画面共有し、「ビデオクリップ用に最適化」をオンにします。

カメラの撮影設定（15/30/60fps、白黒、全体/拡大）をPCから変更できます。
全画面はF11または映像ダブルクリック、解除はEscです。切断ボタンを押すと自動接続も停止します。

## 技術選定

Python + PySide6/Qt Widgetsを選びました。日本語のWindows UI、アスペクト比維持表示、
ユーザー単位配布を短い依存経路で実装できます。PyAVのFFmpegデコーダを使い、
外部プレーヤープロセスやブラウザのRTSP非対応に依存しません。
パッケージ処理ではPATH由来のICU 78を除外し、Windows 11標準のICU APIを使います。
これはQtCoreのDLL読み込みエラーを防ぐために実機で確認した対策です。
映像はソフトウェアデコードです。GPUハードウェアデコードは実装していません。

RTSPの握手とRTP再構成は `protocol.py`、受信ワーカーは `receiver.py` に分離しました。
iOSの `Content-Base: rtsp://0.0.0.0:8554/live/` を接続先IPv4で補正します。
TCPインターリーブのみを使い、SPS/PPS・FU-A・STAP-Aに対応します。
DESCRIBE 503は1秒間隔で最大5回再試行します。接続断は1→2→5秒で再接続します。
RTSPが3回失敗した場合だけMJPEGへ切り替え、予備経路であることを画面に表示します。
予備経路の使用中にRTSPへ戻すには「接続」を押してください。

最新フレーム1枚だけをUIへ渡し、イベントキューに映像が蓄積しない設計です。
`/status` は映像と独立して読み、`measuredFps=0` は「iPhone のアプリを前面に戻してください」と表示します。
受信fpsと帯域はPCで測定します。RTSP帯域値はアプリで読んだTCPペイロード量であり、
Ethernet/IP/TCPのヘッダ分を含みません。iPhoneから取得した撮影fpsとは別です。

## 開発・検証

Python 3.12環境で、リポジトリ直下から実行します。
**モックサーバ（`tools/mock-handcam.py`）と計測スクリプトはこのリポジトリに含めていません。**
iPhone 実機を相手に動かしてください。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r windows/requirements.txt
.venv\Scripts\python.exe tools/mock-handcam.py --fps 30 --mono --ip 127.0.0.1
# 別ターミナル
.venv\Scripts\python.exe windows/app.py
.venv\Scripts\python.exe -m unittest discover -s windows/tests -v
.venv\Scripts\python.exe tools/check-stream.py --seconds 12
powershell -File windows/build.ps1
```

モックはmDNS、RTSP/TCP、MJPEG、statusを実装し、最初のDESCRIBE 2回を503にします。
モック映像には細線、日本語、数式、白黒パッチ、1秒更新の時刻表示があります。
`--resolution 4k` と `--fps 15|30|60` に対応します。遠隔のPCから使う場合は
`--ip` にモックPCのLAN IPv4を指定します。`/control` はモックでは実装していません。

自動検証用UI引数: `--ip`、`--quit-after 秒`、`--metrics JSONLパス`、
`--screenshot PNGパス`、`--capture-after 秒`。画面記録は自アプリのみを対象にします。

依存ライブラリのライセンスは `licenses/` に収録しています（PySide6/Qt は LGPL-3.0、PyAV 経由の FFmpeg は GPL/LGPL）。
署名付きインストーラとしての配布はまだ行っていません。実行ファイルを配る場合、
コード署名が無いと Windows SmartScreen の警告が出ます。

## お問い合わせ

otsukadon2017@icloud.com / [サポートページ](https://ottub.github.io/temoto-camera/support.html)
