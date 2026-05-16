import io
import requests
import re
import json
import pyaudio
import wave
import tempfile
import os
import glob
import yaml
import threading
import queue
from datetime import datetime

# ===== 設定ファイル読み込み =====
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def load_config() -> dict:
    config_path = os.path.join(BASE_DIR, "config.yaml")
    with open(config_path, encoding="utf-8") as f:
        return yaml.safe_load(f)

def load_character(character_key: str) -> dict:
    char_path = os.path.join(BASE_DIR, "characters", f"{character_key}.yaml")
    if not os.path.exists(char_path):
        raise FileNotFoundError(f"キャラクターファイルが見つかりません: {char_path}")
    with open(char_path, encoding="utf-8") as f:
        return yaml.safe_load(f)

def list_characters() -> list[tuple[str, str]]:
    pattern = os.path.join(BASE_DIR, "characters", "*.yaml")
    result = []
    for path in sorted(glob.glob(pattern)):
        key = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        result.append((key, data.get("display_label", data.get("name", key))))
    return result

# ===== キャラクター選択 =====
def select_character(config: dict) -> tuple[str, dict]:
    characters = list_characters()
    if not characters:
        print("エラー: characters/ フォルダにキャラクターファイルがありません。")
        exit(1)

    print("\n=== キャラクターを選択してください ===")
    for i, (key, label) in enumerate(characters, 1):
        default_mark = " ※デフォルト" if key == config.get("default_character") else ""
        print(f"  {i}. {label}{default_mark}")
    print(f"  そのままEnterを押すとデフォルト({config.get('default_character')})を使用")
    print("-" * 40)

    while True:
        choice = input("番号を入力 > ").strip()
        if choice == "":
            default_key = config.get("default_character", characters[0][0])
            return default_key, load_character(default_key)
        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(characters):
                key, _ = characters[idx]
                return key, load_character(key)
        print(f"1〜{len(characters)} の番号を入力してください。")

# ===== 会話履歴の初期化 =====
def build_initial_history(char: dict) -> list[dict]:
    history = [{"role": "system", "content": char["system_prompt"]}]
    for example in char.get("few_shot_examples", []):
        history.append({"role": "user",      "content": example["user"]})
        history.append({"role": "assistant", "content": example["assistant"]})
    return history

# ===== 語尾後処理 =====
def apply_suffix_replacements(text: str, char: dict) -> str:
    for pair in char.get("suffix_replacements", []):
        pattern, replacement = pair[0], pair[1]
        text = re.sub(re.escape(pattern), replacement, text)
    text = re.sub(r'です$', 'ですわ' if "めたん" in char["name"] else 'なのだ', text)
    text = re.sub(r'ます$', 'ますわ' if "めたん" in char["name"] else 'のだ', text)
    return text

# ===== LLM ストリーミング → 文節キューに分割して送出 =====
SENTENCE_DELIMITERS = re.compile(r'(?<=[。！？\.\!\?])\s*')

def stream_llm_to_queue(user_input: str, history: list, config: dict, char: dict,
                         sentence_queue: queue.Queue, full_answer_holder: list,
                         max_tokens: int | None = None,
                         print_stream: bool = False):
    """
    LLMをストリーミングで呼び出し、文が完成するたびに sentence_queue へ送る。
    print_stream=True のとき、トークンを受信するたびにリアルタイムで画面に表示する。
    """
    history.append({"role": "user", "content": user_input})
    lm_cfg = config["lm_studio"]
    payload = {
        "model": lm_cfg["model"],
        "messages": history,
        "temperature": lm_cfg.get("temperature", 0.7),
        "max_tokens": max_tokens if max_tokens else lm_cfg.get("max_tokens", 512),
        "stream": True,
    }

    buffer = ""
    full_text = ""

    try:
        with requests.post(lm_cfg["url"], json=payload, stream=True) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines():
                if not raw_line:
                    continue
                line = raw_line.decode("utf-8")
                if not line.startswith("data:"):
                    continue
                data_str = line[len("data:"):].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                    delta = chunk["choices"][0]["delta"].get("content", "")
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue

                # ★ トークンをリアルタイムで表示
                if print_stream and delta:
                    print(delta, end="", flush=True)

                buffer += delta
                full_text += delta

                parts = SENTENCE_DELIMITERS.split(buffer)
                for sentence in parts[:-1]:
                    sentence = sentence.strip()
                    if sentence:
                        sentence_queue.put(sentence)
                buffer = parts[-1]

        if buffer.strip():
            sentence_queue.put(buffer.strip())

        # ストリーム表示後に改行を入れて整える
        if print_stream:
            print()

        full_text_clean = apply_suffix_replacements(full_text, char)
        history.append({"role": "assistant", "content": full_text_clean})
        full_answer_holder.append(full_text_clean)

    except Exception as e:
        if print_stream:
            print()
        sentence_queue.put(f"（エラー: {e}）")
    finally:
        sentence_queue.put(None)

# ===== VOICEVOX 音声合成 =====
def synthesize(text: str, config: dict, speaker_id: int) -> bytes | None:
    base_url = config["voicevox"]["url"]
    try:
        q = requests.post(
            f"{base_url}/audio_query",
            params={"text": text, "speaker": speaker_id}
        )
        q.raise_for_status()
        s = requests.post(
            f"{base_url}/synthesis",
            params={"speaker": speaker_id},
            json=q.json(),
            headers={"Content-Type": "application/json"}
        )
        s.raise_for_status()
        return s.content
    except Exception:
        return None

# ===== WAV結合 =====
def merge_wav_bytes(wav_list: list[bytes]) -> bytes:
    """複数のWAVバイト列をひとつに結合して返す"""
    if not wav_list:
        return b""

    frames_all = b""
    params = None

    for wav_data in wav_list:
        buf = io.BytesIO(wav_data)
        with wave.open(buf, "rb") as wf:
            if params is None:
                params = wf.getparams()
            frames_all += wf.readframes(wf.getnframes())

    out_buf = io.BytesIO()
    with wave.open(out_buf, "wb") as wf_out:
        wf_out.setparams(params)
        wf_out.writeframes(frames_all)

    return out_buf.getvalue()

def save_wav(wav_data: bytes, filepath: str):
    """WAVバイト列をファイルに保存する"""
    with open(filepath, "wb") as f:
        f.write(wav_data)
    print(f"\n💾 音声ファイルを保存しました: {filepath}")

# ===== 音声再生 =====
def play_audio(wav_data: bytes):
    buf = io.BytesIO(wav_data)
    wf = wave.open(buf, "rb")
    p = pyaudio.PyAudio()
    stream = p.open(
        format=p.get_format_from_width(wf.getsampwidth()),
        channels=wf.getnchannels(),
        rate=wf.getframerate(),
        output=True
    )
    chunk = 1024
    data = wf.readframes(chunk)
    while data:
        stream.write(data)
        data = wf.readframes(chunk)
    stream.stop_stream()
    stream.close()
    p.terminate()
    wf.close()

# ===== パイプライン：合成→再生、WAVを収集して返す =====
def synth_and_play_pipeline(sentence_queue: queue.Queue, config: dict,
                             speaker_id: int, char: dict,
                             collect_wav: bool = False) -> list[bytes]:
    """
    sentence_queue から文節を受け取り合成→再生。
    collect_wav=True のとき、合成したWAVをリストで返す。
    """
    audio_queue: queue.Queue[bytes | None] = queue.Queue(maxsize=2)
    collected: list[bytes] = []

    def synth_worker():
        while True:
            sentence = sentence_queue.get()
            if sentence is None:
                audio_queue.put(None)
                break
            sentence = apply_suffix_replacements(sentence, char)
            wav = synthesize(sentence, config, speaker_id)
            if wav:
                audio_queue.put(wav)

    synth_thread = threading.Thread(target=synth_worker, daemon=True)
    synth_thread.start()

    while True:
        wav = audio_queue.get()
        if wav is None:
            break
        if collect_wav:
            collected.append(wav)
        play_audio(wav)

    synth_thread.join()
    return collected

# ===== 朗読モード =====
def story_mode(config: dict, char: dict):
    """昔話を1話生成・朗読し、WAVファイルに保存する"""
    print("\n=== 📖 朗読モード ===")
    print("読んでほしい昔話のタイトルや内容を入力してください。")
    print("（例：「桃太郎」「浦島太郎」「こぶとりじいさん」など）")
    print("Enterだけで押すとキャンセルします。")
    print("-" * 40)

    title = input("昔話のタイトル > ").strip()
    if not title:
        print("朗読モードをキャンセルしました。")
        return

    # 出力フォルダの準備
    output_dir = os.path.join(BASE_DIR, "output")
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_title = re.sub(r'[\\/:*?"<>|]', "_", title)
    output_path = os.path.join(output_dir, f"{timestamp}_{safe_title}.wav")

    story_prompt = (
        f"「{title}」という昔話を子ども向けの読み聞かせとして、"
        f"わかりやすく1話分を作ってください。"
        f"起承転結が揃った完結した物語にしてください。"
        f"余計な前置きや説明は不要です。物語だけを書いてください。"
    )

    print(f"\n「{title}」を生成・朗読します。\n")
    print("-" * 40)
    print(f"【{title}】\n")

    history = build_initial_history(char)
    sentence_queue: queue.Queue[str | None] = queue.Queue()
    full_answer_holder: list[str] = []

    llm_thread = threading.Thread(
        target=stream_llm_to_queue,
        args=(story_prompt, history, config, char,
              sentence_queue, full_answer_holder, 2048, True),  # ★ print_stream=True
        daemon=True
    )
    llm_thread.start()

    # 合成＋再生＋WAV収集（テキスト表示はストリーム側で行うため collect_wav のみ）
    wav_chunks = synth_and_play_pipeline(
        sentence_queue, config, char["speaker_id"], char,
        collect_wav=True
    )

    llm_thread.join()

    # WAV結合して保存
    if wav_chunks:
        print("\nWAVファイルを結合・保存中...")
        merged = merge_wav_bytes(wav_chunks)
        save_wav(merged, output_path)
    else:
        print("音声データがありませんでした。")

# ===== メイン =====
def main():
    config = load_config()
    char_key, char = select_character(config)
    msgs = char.get("messages", {})

    print(f"\n=== LM Studio × VOICEVOX | {char['display_label']} ===")
    print(f"話者ID: {char['speaker_id']} | 終了: 'quit' | 切替: '/switch' | 朗読: '/story'")
    print("-" * 50)

    history = build_initial_history(char)

    while True:
        user_input = input("\nあなた: ").strip()
        if not user_input:
            continue

        # 終了
        if user_input.lower() in ["quit", "exit", "終了"]:
            print(msgs.get("goodbye", "終了します。"))
            break

        # キャラクター切り替え
        if user_input.lower() == "/switch":
            char_key, char = select_character(config)
            msgs = char.get("messages", {})
            history = build_initial_history(char)
            print(f"キャラクターを「{char['display_label']}」に切り替えました！")
            continue

        # 朗読モード
        if user_input.lower() == "/story":
            story_mode(config, char)
            continue

        # 通常チャット
        try:
            sentence_queue: queue.Queue[str | None] = queue.Queue()
            full_answer_holder: list[str] = []

            # ★ キャラクター名を先に表示してからストリーム開始
            print(f"{char['name']}: ", end="", flush=True)

            llm_thread = threading.Thread(
                target=stream_llm_to_queue,
                args=(user_input, history, config, char,
                      sentence_queue, full_answer_holder, None, True),  # ★ print_stream=True
                daemon=True
            )
            llm_thread.start()

            synth_and_play_pipeline(sentence_queue, config, char["speaker_id"], char)

            llm_thread.join()

        except requests.exceptions.ConnectionError as e:
            print(f"\n接続エラー: {e}")
            print(msgs.get("error", "LM StudioとVOICEVOXが起動しているか確認してください。"))

if __name__ == "__main__":
    main()
