# LM Studio × VOICEVOX チャット

ローカルLLM（LM Studio）の回答を、VOICEVOX のキャラクターボイスでリアルタイムに読み上げるチャットアプリです。

LLMのストリーミング出力を文節単位で分割し、合成・再生をパイプライン処理することで、質問してからできるだけ早く喋り始めます。

---

## 機能

- ローカルLLM（LM Studio）とのチャット
- VOICEVOX によるリアルタイム音声読み上げ
- キャラクターごとの口調・語尾・話者IDをYAMLで管理
- 起動時・チャット中のキャラクター切り替え
- ストリーミング＋パイプライン処理による低遅延再生
- 昔話を1話生成して朗読し、WAVファイルに保存する朗読モード

---

## 動作環境

| ソフトウェア | バージョン |
|---|---|
| Python | 3.13以上 |
| LM Studio | 最新版 |
| VOICEVOX | 最新版 |

---

## セットアップ

### 1. リポジトリのクローン

```bash
git clone https://github.com/TakkunRed/LMStudio-Voicevox-Story.git
cd LMStudio-Voicevox-Story
```

### 2. 依存ライブラリのインストール

```bash
pip install requests pyaudio pyyaml
```

> **macOSの場合：** PyAudioのインストール前に `brew install portaudio` を実行してください。  
> **Windowsの場合：** PyAudioのインストールに失敗する場合は `pip install pipwin && pipwin install pyaudio` をお試しください。

uvを使う場合：

```bash
uv sync
```

### 3. LM Studio の準備

1. LM Studio を起動し、使用したいモデルをロードする
2. 「Local Server」タブを開き「Start Server」をクリック
3. サーバーが `http://localhost:1234` で起動していることを確認

### 4. VOICEVOX の準備

1. VOICEVOX を起動する
2. APIサーバーが `http://localhost:50021` で起動していることを確認

---

## 設定

### `config.yaml` — 接続設定

```yaml
lm_studio:
  url: "http://localhost:1234/v1/chat/completions"
  model: "local-model"   # LM Studio でロードしているモデル名に合わせる
  temperature: 0.7
  max_tokens: 512        # 通常チャット用。朗読モードは自動で 2048 に拡張

voicevox:
  url: "http://localhost:50021"

default_character: "zundamon"  # 起動時のデフォルトキャラクター
```

`model` は LM Studio の「Local Server」タブに表示されているモデル名と一致させてください。

### `characters/*.yaml` — キャラクター設定

各キャラクターの設定は `characters/` フォルダの YAML ファイルで管理します。

```yaml
name: "ずんだもん"
speaker_id: 3              # VOICEVOX の話者ID
display_label: "ずんだもん (ノーマル)"

system_prompt: |
  あなたは「ずんだもん」です。
  文末は必ず「なのだ」をつけてください。

few_shot_examples:
  - user: "自己紹介して"
    assistant: "ぼくはずんだもんなのだ！よろしくなのだ！"

suffix_replacements:
  - ["です。", "なのだ。"]
  - ["ます。", "のだ。"]

messages:
  thinking: "考え中なのだ..."
  speaking: "しゃべり中なのだ..."
  goodbye:  "終了するのだ！またね！"
  error:    "LM StudioとVOICEVOXが起動しているか確認してほしいのだ！"
```

#### 話者IDの確認方法

VOICEVOXを起動した状態でブラウザから以下のURLを開くと、全キャラクターと話者IDの一覧が確認できます。

```
http://localhost:50021/speakers
```

#### 収録済みキャラクター

| ファイル名 | キャラクター | 話者ID |
|---|---|---|
| `zundamon.yaml` | ずんだもん（ノーマル） | 3 |
| `metan.yaml` | 四国めたん（ノーマル） | 2 |
| `tsumugi.yaml` | 春日部つむぎ | 8 |

---

## 使い方

### 起動

```bash
python lm_voicevox.py
```

起動するとキャラクター選択メニューが表示されます。

```
=== キャラクターを選択してください ===
  1. ずんだもん (ノーマル) ※デフォルト
  2. 四国めたん (ノーマル)
  3. 春日部つむぎ
----------------------------------------
番号を入力 >
```

番号を入力してEnterを押すとチャットが始まります。そのままEnterを押すと `config.yaml` の `default_character` が選択されます。

### チャット中のコマンド

| 入力 | 動作 |
|---|---|
| `quit` / `exit` / `終了` | アプリを終了する |
| `/switch` | キャラクターを切り替える（会話履歴はリセット） |
| `/story` | 朗読モードを起動する |

---

## 朗読モード（`/story`）

チャット中に `/story` と入力すると朗読モードに入ります。

```
=== 📖 朗読モード ===
読んでほしい昔話のタイトルや内容を入力してください。
（例：「桃太郎」「浦島太郎」「こぶとりじいさん」など）
----------------------------------------
昔話のタイトル > 桃太郎
```

タイトルを入力するとLLMが昔話を1話生成し、選択中のキャラクターの声でそのまま朗読します。
朗読が終わると `output/` フォルダに WAV ファイルとして自動保存されます。

```
💾 音声ファイルを保存しました: output/20250516_153042_桃太郎.wav
```

### 保存ファイルの仕様

| 項目 | 内容 |
|---|---|
| 保存先 | `output/` フォルダ（自動作成） |
| ファイル名 | `YYYYMMDD_HHMMSS_タイトル.wav` |
| フォーマット | WAV（VOICEVOXの出力そのまま） |

---

## キャラクターの追加

`characters/` フォルダに新しい YAML ファイルを追加するだけで、次回起動時からメニューに表示されます。コードの変更は不要です。

既存のYAMLファイルをコピーして、以下の項目を編集してください。

- `name` — キャラクター名
- `speaker_id` — VOICEVOXの話者ID（`/speakers` APIで確認）
- `display_label` — メニューに表示する名前
- `system_prompt` — 口調・語尾の指示
- `few_shot_examples` — 語尾パターンの会話例（2〜3例推奨）
- `suffix_replacements` — 語尾の後処理変換ルール
- `messages` — UIに表示するメッセージ

---

## フォルダ構成

```
LMStudio-Voicevox/
├── lm_voicevox.py       # メインスクリプト
├── config.yaml          # 接続設定・デフォルトキャラクター
├── characters/
│   ├── zundamon.yaml    # ずんだもん
│   ├── metan.yaml       # 四国めたん
│   └── tsumugi.yaml     # 春日部つむぎ
├── output/              # 朗読モードで生成したWAVファイルの保存先（自動作成）
├── pyproject.toml
└── README.md
```

---

## トラブルシューティング

| 症状 | 原因・対処 |
|---|---|
| `ConnectionError (localhost:1234)` | LM Studio のサーバーが未起動。「Local Server」タブで「Start Server」を押す |
| `ConnectionError (localhost:50021)` | VOICEVOX が未起動。アプリを起動する |
| 音が出ない | PyAudio のインストール失敗、またはPCの既定の出力デバイスを確認する |
| 語尾が正しくない | `system_prompt` と `few_shot_examples` を見直す。`suffix_replacements` に変換ルールを追加する |
| モデルが応答しない | `config.yaml` の `model` 名が LM Studio のモデル名と一致しているか確認する |
| 朗読が途中で切れる | LLMの出力が `max_tokens: 2048` に達している。モデルによってはさらに長い話が生成できない場合がある |
