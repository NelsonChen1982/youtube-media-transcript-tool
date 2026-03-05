#!/usr/bin/env python3
"""
YouTube 影片截圖 + MP3 + Whisper 逐字稿工具
支援兩種 Whisper 引擎：
  - faster-whisper（本地，免費，預設 medium 模型）
  - OpenAI Whisper API（雲端，付費，最高精度）
"""

import os
import re
import json
import shutil
import subprocess
import threading
import uuid
from pathlib import Path
from datetime import datetime
from urllib.parse import urlparse, parse_qs

from flask import Flask, render_template, request, jsonify, send_from_directory

app = Flask(__name__)

BASE_OUTPUT_DIR = Path(__file__).parent / "output"
BASE_OUTPUT_DIR.mkdir(exist_ok=True)

tasks = {}

# 設定
WHISPER_MODEL_SIZE = os.environ.get("WHISPER_MODEL", "medium")
COOKIES_BROWSER = os.environ.get("COOKIES_BROWSER", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")

# faster-whisper 模型（延遲載入）
_fw_model = None


# ===== 持久化 =====

def save_task_metadata(task_id: str):
    task = tasks.get(task_id)
    if not task:
        return
    meta_path = BASE_OUTPUT_DIR / task_id / "metadata.json"
    meta_path.parent.mkdir(exist_ok=True)
    saveable = {k: v for k, v in task.items() if not k.startswith("_")}
    try:
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(saveable, f, ensure_ascii=False, indent=2, default=str)
    except Exception:
        pass


def load_all_tasks():
    for task_dir in BASE_OUTPUT_DIR.iterdir():
        if not task_dir.is_dir():
            continue
        meta_path = task_dir / "metadata.json"
        if meta_path.exists():
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    task = json.load(f)
                task_id = task.get("id", task_dir.name)
                ss_dir = task_dir / "screenshots"
                if ss_dir.exists():
                    task["screenshot_files"] = sorted([f.name for f in ss_dir.glob("*.jpg")])
                for mp3 in task_dir.glob("*.mp3"):
                    task["mp3_file"] = mp3.name
                    break
                # 載入文章（支援新舊格式）
                if not task.get("article"):
                    for af in task_dir.glob("*-文章.txt"):
                        task["article"] = {"article_file": af.name}
                        break
                    else:
                        article_path = task_dir / "article.txt"
                        if article_path.exists():
                            task["article"] = {"article_file": "article.txt"}
                tasks[task_id] = task
            except Exception:
                pass
    print(f"📂 載入了 {len(tasks)} 個歷史任務")


# ===== 工具函式 =====

def check_dependencies():
    missing = []
    for cmd in ["yt-dlp", "ffmpeg", "ffprobe", "deno"]:
        if not shutil.which(cmd):
            missing.append(cmd)
    # 檢查至少有一種 whisper 可用
    has_fw = False
    has_openai = False
    try:
        import faster_whisper
        has_fw = True
    except ImportError:
        pass
    try:
        import openai
        has_openai = bool(OPENAI_API_KEY)
    except ImportError:
        pass
    if not has_fw and not has_openai:
        missing.append("faster-whisper (pip install faster-whisper)")
    return missing, has_fw, has_openai


def extract_video_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname in ('youtu.be',):
        return f"https://www.youtube.com/watch?v={parsed.path.lstrip('/')}"
    if parsed.hostname in ('www.youtube.com', 'youtube.com', 'm.youtube.com'):
        params = parse_qs(parsed.query)
        vid = params.get('v', [None])[0]
        if vid:
            return f"https://www.youtube.com/watch?v={vid}"
    return url


def detect_browsers() -> list:
    import platform
    system = platform.system()
    if system == "Darwin":
        paths = {
            "chrome": "/Applications/Google Chrome.app",
            "firefox": "/Applications/Firefox.app",
            "safari": "/Applications/Safari.app",
            "brave": "/Applications/Brave Browser.app",
            "edge": "/Applications/Microsoft Edge.app",
        }
        priority = ["chrome", "firefox", "brave", "edge", "safari"]
    else:
        paths = {}
        priority = ["firefox", "chrome", "brave", "edge"]
    return [b for b in priority
            if (paths.get(b) and os.path.exists(paths[b])) or (not paths.get(b) and shutil.which(b))]


def get_ytdlp_base_args() -> list:
    args = ["yt-dlp", "--no-playlist", "--remote-components", "ejs:github"]
    browser = COOKIES_BROWSER or (detect_browsers() or [None])[0]
    if browser:
        args += ["--cookies-from-browser", browser]
    return args


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]', '', name)
    return name.strip('. ')[:100] or "untitled"


def get_video_duration(path: str) -> float:
    r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", path],
                       capture_output=True, text=True)
    return float(json.loads(r.stdout)["format"]["duration"])


def fmt_ts(s: float) -> str:
    h, m, sec = int(s // 3600), int((s % 3600) // 60), int(s % 60)
    return f"{h:02d}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def fmt_srt(s: float) -> str:
    h, m, sec, ms = int(s // 3600), int((s % 3600) // 60), int(s % 60), int((s % 1) * 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


# ===== yt-dlp =====

def run_ytdlp_info(url, task=None, timeout=60):
    base = get_ytdlp_base_args()
    cmd = base + ["--no-download", "--print", "%(title)s", "--print", "%(id)s", url]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="超時")


def run_ytdlp_download(url, output_path, task=None, timeout=1800):
    base = get_ytdlp_base_args()
    formats = [
        ("高畫質", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"),
        ("合併格式", "best[ext=mp4]/best"),
        ("任意格式", "best"),
    ]
    last_err = None
    for i, (label, fmt) in enumerate(formats):
        if task:
            task["message"] = f"下載中（{label}，{i+1}/{len(formats)}）..."
        cmd = base + ["-f", fmt, "--merge-output-format", "mp4", "-o", output_path, url]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            if r.returncode == 0:
                return r
            last_err = r.stderr
        except subprocess.TimeoutExpired:
            last_err = "下載超時"
    return subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr=last_err or "失敗")


# ===== Whisper 引擎 =====

# 分段目標：每段最長 15 秒
MAX_SEGMENT_SECONDS = 15


def rechunk_segments_by_words(words: list, max_seconds: float = MAX_SEGMENT_SECONDS) -> list:
    """把 word-level timestamps 重新切成不超過 max_seconds 的段落"""
    if not words:
        return []
    segments = []
    chunk_start = words[0]["start"]
    chunk_words = []

    for w in words:
        # 如果加上這個字會超過上限，先結束目前這段
        if chunk_words and (w["end"] - chunk_start) > max_seconds:
            segments.append({
                "start": chunk_start,
                "end": chunk_words[-1]["end"],
                "text": "".join(cw["word"] for cw in chunk_words).strip(),
            })
            chunk_start = w["start"]
            chunk_words = []
        chunk_words.append(w)

    # 最後一段
    if chunk_words:
        segments.append({
            "start": chunk_start,
            "end": chunk_words[-1]["end"],
            "text": "".join(cw["word"] for cw in chunk_words).strip(),
        })

    return [s for s in segments if s["text"]]


def get_faster_whisper_model():
    global _fw_model
    if _fw_model is None:
        from faster_whisper import WhisperModel
        # 自動選擇 GPU/CPU
        _fw_model = WhisperModel(WHISPER_MODEL_SIZE, device="auto", compute_type="auto")
    return _fw_model


def transcribe_faster_whisper(mp3_path: str, language: str = "auto") -> dict:
    """用 faster-whisper 本地辨識"""
    model = get_faster_whisper_model()
    opts = {}
    if language and language != "auto":
        opts["language"] = language

    segments_iter, info = model.transcribe(
        mp3_path,
        word_timestamps=True,
        # 抑制幻覺：靜音/音樂段落不要亂編文字
        hallucination_silence_threshold=1.0,   # 靜音超過 1 秒就跳過
        no_speech_threshold=0.6,               # 非語音偵測門檻
        condition_on_previous_text=False,       # 不讓前文影響後文（避免重複/編造）
        **opts,
    )

    # 收集所有 word-level timestamps
    all_words = []
    for seg in segments_iter:
        # 過濾幻覺
        if seg.no_speech_prob > 0.6:
            continue
        if seg.words:
            for w in seg.words:
                word_text = w.word if hasattr(w, 'word') else w.get("word", "")
                if word_text.strip():
                    all_words.append({
                        "word": word_text,
                        "start": w.start if hasattr(w, 'start') else w["start"],
                        "end": w.end if hasattr(w, 'end') else w["end"],
                    })

    # 用 word timestamps 重新分段
    segments = rechunk_segments_by_words(all_words)

    return {
        "language": info.language,
        "segments": segments,
        "full_text": " ".join(s["text"] for s in segments),
    }


def transcribe_openai_api(mp3_path: str, language: str = "auto") -> dict:
    """用 OpenAI Whisper API 辨識"""
    from openai import OpenAI
    client = OpenAI(api_key=OPENAI_API_KEY)

    with open(mp3_path, "rb") as f:
        opts = {
            "model": "whisper-1",
            "file": f,
            "response_format": "verbose_json",
            "timestamp_granularities": ["word", "segment"],
            # 提示詞：提供詞彙上下文，幫助辨識準確度（不要用指令式語句，否則會被當成內容輸出）
            "prompt": "身心動態、肩頸、口腔、顎骨、舌頭、吐氣、吸氣、脊椎、骨盆、軀幹、肛門、腳趾、腳掌、腳跟。",
        }
        if language and language != "auto":
            opts["language"] = language

        result = client.audio.transcriptions.create(**opts)

    # 優先使用 word-level timestamps 來重新分段
    words_data = getattr(result, "words", None) or []
    if words_data:
        all_words = []
        for w in words_data:
            word_text = (w["word"] if isinstance(w, dict) else w.word).strip()
            if word_text:
                all_words.append({
                    "word": w["word"] if isinstance(w, dict) else w.word,
                    "start": w["start"] if isinstance(w, dict) else w.start,
                    "end": w["end"] if isinstance(w, dict) else w.end,
                })
        segments = rechunk_segments_by_words(all_words)
    else:
        # fallback: 用 segment-level（過濾幻覺）
        segments = []
        for seg in (result.segments or []):
            text = (seg["text"] if isinstance(seg, dict) else seg.text).strip()
            no_speech = (seg.get("no_speech_prob", 0) if isinstance(seg, dict)
                         else getattr(seg, "no_speech_prob", 0))
            if no_speech and no_speech > 0.6:
                continue
            if not text or len(text) < 2:
                continue
            segments.append({
                "start": seg["start"] if isinstance(seg, dict) else seg.start,
                "end": seg["end"] if isinstance(seg, dict) else seg.end,
                "text": text,
            })

    return {
        "language": result.language or "unknown",
        "segments": segments,
        "full_text": result.text,
    }


def transcribe_with_whisper(mp3_path: str, output_dir: str, task: dict,
                            language: str = "auto", engine: str = "faster-whisper",
                            safe_title: str = "transcript"):
    """統一的逐字稿函式，支援兩種引擎"""

    task["message"] = f"正在辨識語音（{engine}）..."

    if engine == "openai-api":
        if not OPENAI_API_KEY:
            raise Exception("未設定 OPENAI_API_KEY 環境變數")
        result = transcribe_openai_api(mp3_path, language)
        model_name = "openai-api (whisper-1)"
    else:
        task["message"] = f"正在載入 faster-whisper 模型（{WHISPER_MODEL_SIZE}）..."
        result = transcribe_faster_whisper(mp3_path, language)
        model_name = f"faster-whisper ({WHISPER_MODEL_SIZE})"

    detected_lang = result["language"]
    segments = result["segments"]

    # 產生純文字逐字稿
    transcript_lines = [f"[{fmt_ts(s['start'])} → {fmt_ts(s['end'])}]  {s['text']}" for s in segments]
    transcript_text = "\n".join(transcript_lines)

    # 檔名使用影片標題
    txt_filename = f"{safe_title}.txt"
    srt_filename = f"{safe_title}.srt"
    json_filename = f"{safe_title}.json"

    # 儲存 TXT
    txt_path = os.path.join(output_dir, txt_filename)
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(f"逐字稿：{task.get('title', '')}\n")
        f.write(f"產生時間：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"引擎：{model_name}\n")
        f.write(f"語言：{detected_lang}（指定：{language}）\n")
        f.write("=" * 60 + "\n\n")
        f.write(transcript_text)

    # 儲存 SRT
    srt_path = os.path.join(output_dir, srt_filename)
    with open(srt_path, "w", encoding="utf-8") as f:
        for i, seg in enumerate(segments, 1):
            f.write(f"{i}\n{fmt_srt(seg['start'])} --> {fmt_srt(seg['end'])}\n{seg['text']}\n\n")

    # 儲存 JSON
    json_path = os.path.join(output_dir, json_filename)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({
            "engine": engine,
            "model": model_name,
            "language": detected_lang,
            "language_specified": language,
            "segments": segments,
            "full_text": result["full_text"],
        }, f, ensure_ascii=False, indent=2)

    return {
        "engine": engine,
        "model": model_name,
        "language": detected_lang,
        "language_specified": language,
        "txt_file": txt_filename,
        "srt_file": srt_filename,
        "json_file": json_filename,
        "segment_count": len(segments),
        "full_text": result["full_text"][:500],
    }


# ===== 文章生成 =====

ARTICLE_SYSTEM_PROMPT = """你是一位專精於身心動態、身體覺察與動作教育的文字工作者。你的任務是根據影片的逐字稿，為這支影片撰寫一篇介紹文章。

寫作風格與原則：
1. 語氣溫暖、邀請式，像是一位有經驗的引導者在和讀者說話
2. 不要逐步列出動作步驟或教學指令，而是描述這支練習的「核心意圖」和「身體哲學」
3. 用讀者容易共鳴的方式，說明為什麼這個部位/這種練習值得被注意
4. 點出練習者可能會發現的感受或變化（例如「有些人會發現...」「你可能會注意到...」）
5. 將具體的身體部位連結到更大的身體協調關係（例如口腔→頸部→肩膀→呼吸）
6. 最後一段帶出練習的核心價值：不是矯正或用力，而是透過感受，重新認識自己的身體

文章結構：
- 第一段：總結這支練習的主題與切入點（1-3句精簡摘要）
- 第二段：為什麼這個部位常被忽略，以及它如何影響身體其他部分
- 第三段：用邀請式語氣描述練習中可能帶來的體驗與發現
- 第四段：收尾，帶出身體對話的概念，而非訓練或矯正

重要限制：
- 全文使用繁體中文
- 不要使用任何 markdown 格式（無標題、無粗體、無列表符號）
- 不要虛構逐字稿中沒有的動作或內容
- 如果逐字稿品質不佳或內容太少，盡可能從影片標題推測內容主題來撰寫，但要誠實標注
- 每段之間空一行
- 總長度約 300-500 字"""


def generate_article(title: str, transcript_text: str, output_dir: str, task: dict,
                     safe_title: str = "article") -> dict:
    """用 OpenAI Chat API 根據逐字稿生成影片介紹文章"""
    if not OPENAI_API_KEY:
        return {"error": "未設定 OPENAI_API_KEY，無法生成文章"}

    from openai import OpenAI
    client = OpenAI(api_key=OPENAI_API_KEY)

    user_prompt = f"""影片標題：{title}

以下是這支影片的逐字稿：
{transcript_text}

請根據以上逐字稿，為這支影片撰寫介紹文章。"""

    try:
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": ARTICLE_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.7,
            max_tokens=2000,
        )
        article_text = response.choices[0].message.content.strip()
    except Exception as e:
        return {"error": f"文章生成失敗：{str(e)}"}

    # 儲存文章（檔名：影片標題-文章.txt）
    article_filename = f"{safe_title}-文章.txt"
    article_path = os.path.join(output_dir, article_filename)
    with open(article_path, "w", encoding="utf-8") as f:
        f.write(f"影片文章：{title}\n")
        f.write(f"產生時間：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write("=" * 60 + "\n\n")
        f.write(article_text)

    return {
        "article_file": article_filename,
        "article_text": article_text,
    }


# ===== 主處理流程 =====

def process_video(task_id, url, enable_whisper=True, language="auto", engine="faster-whisper"):
    task = tasks[task_id]
    try:
        clean_url = extract_video_url(url)
        task["clean_url"] = clean_url
        task_dir = BASE_OUTPUT_DIR / task_id
        task_dir.mkdir(exist_ok=True)
        screenshots_dir = task_dir / "screenshots"
        screenshots_dir.mkdir(exist_ok=True)

        # 計算總步驟數：4 基本 + whisper + 文章
        total = 4
        if enable_whisper:
            total += 1  # 步驟 5: whisper
            if OPENAI_API_KEY:
                total += 1  # 步驟 6: 文章生成

        # 步驟 1
        task["status"] = "downloading"
        task["message"] = "正在取得影片資訊..."
        task["progress"] = {"step": 1, "total_steps": total}

        info = run_ytdlp_info(clean_url, task=task)
        if info.returncode != 0:
            raise Exception(f"無法取得影片資訊：{info.stderr}")
        lines = info.stdout.strip().split('\n')
        task["title"] = lines[0] if lines else "untitled"
        safe_title = sanitize_filename(task["title"])

        # 步驟 2
        task["progress"]["step"] = 2
        video_path = str(task_dir / f"{safe_title}.mp4")
        dl = run_ytdlp_download(clean_url, video_path, task=task)
        if dl.returncode != 0:
            raise Exception(f"下載失敗：{dl.stderr}")
        if not os.path.exists(video_path):
            for f in task_dir.glob(f"{safe_title}.*"):
                if f.suffix in ('.mp4', '.mkv', '.webm'):
                    video_path = str(f)
                    break
        if not os.path.exists(video_path):
            raise Exception("影片檔案找不到")

        # 步驟 3
        duration = get_video_duration(video_path)
        task["duration"] = duration
        task["total_screenshots"] = int(duration // 10) + 1
        task["status"] = "screenshots"
        task["message"] = f"正在擷取截圖（約 {task['total_screenshots']} 張）..."
        task["progress"]["step"] = 3

        subprocess.run(
            ["ffmpeg", "-i", video_path, "-vf", "fps=1/10", "-q:v", "2",
             "-start_number", "0", str(screenshots_dir / "frame_%04d.jpg")],
            capture_output=True, text=True, timeout=1800, check=True)

        task["actual_screenshots"] = len(list(screenshots_dir.glob("frame_*.jpg")))
        for i, img in enumerate(sorted(screenshots_dir.glob("frame_*.jpg"))):
            s = i * 10
            img.rename(screenshots_dir / f"{s//3600:02d}h{(s%3600)//60:02d}m{s%60:02d}s.jpg")

        # 步驟 4
        task["status"] = "converting"
        task["message"] = "正在轉換 MP3..."
        task["progress"]["step"] = 4
        mp3_path = str(task_dir / f"{safe_title}.mp3")
        subprocess.run(
            ["ffmpeg", "-i", video_path, "-vn", "-acodec", "libmp3lame",
             "-ab", "192k", "-ar", "44100", mp3_path],
            capture_output=True, text=True, timeout=600, check=True)
        task["mp3_file"] = os.path.basename(mp3_path)

        # 步驟 5: 逐字稿
        if enable_whisper:
            task["status"] = "transcribing"
            task["progress"]["step"] = 5
            ti = transcribe_with_whisper(mp3_path, str(task_dir), task, language, engine, safe_title)
            task["transcript"] = ti
            task["message"] = f"逐字稿完成（{ti['engine']}，語言：{ti['language']}）"

            # 步驟 6: 文章生成
            if OPENAI_API_KEY:
                task["status"] = "generating_article"
                task["progress"]["step"] = 6
                task["message"] = "正在根據逐字稿生成影片文章..."
                # 讀取完整逐字稿
                txt_path = os.path.join(str(task_dir), ti["txt_file"])
                full_transcript = ""
                if os.path.exists(txt_path):
                    with open(txt_path, "r", encoding="utf-8") as f:
                        full_transcript = f.read()
                article_info = generate_article(task["title"], full_transcript, str(task_dir), task, safe_title)
                task["article"] = article_info
                if "error" not in article_info:
                    task["message"] = "文章生成完成！"
                else:
                    task["message"] = f"文章生成失敗：{article_info['error']}"

        # 清理影片
        if os.path.exists(video_path):
            os.remove(video_path)

        task["status"] = "done"
        task["message"] = "全部處理完成！"
        task["screenshot_files"] = sorted([f.name for f in screenshots_dir.glob("*.jpg")])
        task["completed_at"] = datetime.now().isoformat()
        save_task_metadata(task_id)

    except Exception as e:
        task["status"] = "error"
        task["message"] = f"錯誤：{str(e)}"
        save_task_metadata(task_id)


def retranscribe_task(task_id, language="auto", engine="faster-whisper"):
    task = tasks[task_id]
    task_dir = BASE_OUTPUT_DIR / task_id
    safe_title = sanitize_filename(task.get("title", "untitled"))
    try:
        total_steps = 2 if OPENAI_API_KEY else 1
        task["status"] = "transcribing"
        task["message"] = "正在重新產生逐字稿..."
        task["progress"] = {"step": 1, "total_steps": total_steps}

        mp3_path = next((str(f) for f in task_dir.glob("*.mp3")), None)
        if not mp3_path:
            raise Exception("找不到 MP3 檔案")

        ti = transcribe_with_whisper(mp3_path, str(task_dir), task, language, engine, safe_title)
        task["transcript"] = ti
        task["message"] = f"逐字稿完成（{ti['engine']}，語言：{ti['language']}）"

        # 重跑文章
        if OPENAI_API_KEY:
            task["status"] = "generating_article"
            task["progress"]["step"] = 2
            task["message"] = "正在重新生成影片文章..."
            txt_path = str(task_dir / ti["txt_file"])
            full_transcript = ""
            if os.path.exists(txt_path):
                with open(txt_path, "r", encoding="utf-8") as f:
                    full_transcript = f.read()
            article_info = generate_article(task.get("title", ""), full_transcript, str(task_dir), task, safe_title)
            task["article"] = article_info

        task["status"] = "done"
        task["message"] = "逐字稿與文章更新完成！"
        save_task_metadata(task_id)
    except Exception as e:
        task["status"] = "done"
        task["message"] = f"逐字稿重跑失敗：{str(e)}"
        save_task_metadata(task_id)


def regenerate_article_task(task_id):
    """只重跑文章生成（不重跑 Whisper）"""
    task = tasks[task_id]
    task_dir = BASE_OUTPUT_DIR / task_id
    safe_title = sanitize_filename(task.get("title", "untitled"))
    try:
        task["status"] = "generating_article"
        task["message"] = "正在重新生成影片文章..."
        task["progress"] = {"step": 1, "total_steps": 1}

        # 找逐字稿檔案（可能是新格式 {title}.txt 或舊格式 transcript.txt）
        transcript_info = task.get("transcript", {})
        txt_file = transcript_info.get("txt_file", f"{safe_title}.txt") if transcript_info else f"{safe_title}.txt"
        txt_path = str(task_dir / txt_file)
        if not os.path.exists(txt_path):
            # fallback: 舊格式
            txt_path = str(task_dir / "transcript.txt")
        if not os.path.exists(txt_path):
            # fallback: 找任何 .txt 檔案
            for f in task_dir.glob("*.txt"):
                if "-文章" not in f.name:
                    txt_path = str(f)
                    break
        if not os.path.exists(txt_path):
            raise Exception("找不到逐字稿檔案")
        with open(txt_path, "r", encoding="utf-8") as f:
            full_transcript = f.read()

        article_info = generate_article(task.get("title", ""), full_transcript, str(task_dir), task, safe_title)
        task["article"] = article_info
        task["status"] = "done"
        task["message"] = "文章重新生成完成！"
        save_task_metadata(task_id)
    except Exception as e:
        task["status"] = "done"
        task["message"] = f"文章生成失敗：{str(e)}"
        save_task_metadata(task_id)


# ===== 路由 =====

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/check", methods=["GET"])
def api_check():
    missing, has_fw, has_openai = check_dependencies()
    return jsonify({
        "ok": len(missing) == 0,
        "missing": missing,
        "engines": {
            "faster-whisper": has_fw,
            "openai-api": has_openai,
        },
        "openai_key_set": bool(OPENAI_API_KEY),
        "model": WHISPER_MODEL_SIZE,
    })


@app.route("/api/process", methods=["POST"])
def api_process():
    data = request.json
    url = data.get("url", "").strip()
    enable_whisper = data.get("whisper", True)
    language = data.get("language", "zh")
    engine = data.get("engine", "openai-api" if OPENAI_API_KEY else "faster-whisper")

    if not url:
        return jsonify({"error": "請輸入 YouTube 網址"}), 400
    if not re.match(r'https?://(www\.)?(youtube\.com|youtu\.be|m\.youtube\.com)/', url):
        return jsonify({"error": "請輸入有效的 YouTube 網址"}), 400

    task_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    tasks[task_id] = {
        "id": task_id, "url": url, "status": "queued",
        "message": "任務已建立...", "title": "", "duration": 0,
        "total_screenshots": 0, "actual_screenshots": 0,
        "screenshot_files": [], "mp3_file": "", "transcript": None,
        "language": language, "engine": engine,
        "progress": {"step": 0, "total_steps": 5 if enable_whisper else 4},
        "created_at": datetime.now().isoformat(),
    }

    threading.Thread(target=process_video,
                     args=(task_id, url, enable_whisper, language, engine),
                     daemon=True).start()
    return jsonify({"task_id": task_id})


@app.route("/api/retranscribe/<task_id>", methods=["POST"])
def api_retranscribe(task_id):
    task = tasks.get(task_id)
    if not task:
        return jsonify({"error": "任務不存在"}), 404
    if task.get("status") not in ("done", "error"):
        return jsonify({"error": "任務尚未完成"}), 400

    data = request.json or {}
    language = data.get("language", "zh")
    engine = data.get("engine", "openai-api" if OPENAI_API_KEY else "faster-whisper")
    task["language"] = language
    task["engine"] = engine

    threading.Thread(target=retranscribe_task,
                     args=(task_id, language, engine),
                     daemon=True).start()
    return jsonify({"ok": True, "task_id": task_id})


@app.route("/api/regenerate-article/<task_id>", methods=["POST"])
def api_regenerate_article(task_id):
    task = tasks.get(task_id)
    if not task:
        return jsonify({"error": "任務不存在"}), 404
    if task.get("status") not in ("done", "error"):
        return jsonify({"error": "任務尚未完成"}), 400
    if not OPENAI_API_KEY:
        return jsonify({"error": "未設定 OPENAI_API_KEY"}), 400

    threading.Thread(target=regenerate_article_task,
                     args=(task_id,), daemon=True).start()
    return jsonify({"ok": True, "task_id": task_id})


@app.route("/api/status/<task_id>")
def api_status(task_id):
    task = tasks.get(task_id)
    return jsonify(task) if task else (jsonify({"error": "不存在"}), 404)


@app.route("/api/files/<task_id>/screenshots/<filename>")
def api_screenshot(task_id, filename):
    return send_from_directory(str(BASE_OUTPUT_DIR / task_id / "screenshots"), filename)


@app.route("/api/files/<task_id>/mp3/<filename>")
def api_mp3(task_id, filename):
    return send_from_directory(str(BASE_OUTPUT_DIR / task_id), filename, as_attachment=True)


@app.route("/api/files/<task_id>/transcript/<filename>")
def api_transcript(task_id, filename):
    return send_from_directory(str(BASE_OUTPUT_DIR / task_id), filename, as_attachment=True)


@app.route("/api/files/<task_id>/article/<filename>")
def api_article(task_id, filename):
    return send_from_directory(str(BASE_OUTPUT_DIR / task_id), filename, as_attachment=True)


@app.route("/api/history")
def api_history():
    return jsonify([{
        "id": tid, "title": t.get("title", ""), "status": t.get("status", ""),
        "url": t.get("url", ""), "duration": t.get("duration", 0),
        "actual_screenshots": t.get("actual_screenshots", 0),
        "mp3_file": t.get("mp3_file", ""), "transcript": t.get("transcript"),
        "language": t.get("language", "auto"), "engine": t.get("engine", ""),
        "article": t.get("article"),
        "created_at": t.get("created_at", ""), "completed_at": t.get("completed_at", ""),
    } for tid, t in sorted(tasks.items(), reverse=True)])


if __name__ == "__main__":
    print("=" * 55)
    print("  YouTube 影片截圖 + MP3 + Whisper 逐字稿工具")
    print("=" * 55)

    missing, has_fw, has_openai = check_dependencies()
    if missing:
        print(f"\n⚠️  缺少：{', '.join(missing)}")
    else:
        print("\n✅ 所有依賴已就緒")

    load_all_tasks()

    engines = []
    if has_fw:
        engines.append(f"faster-whisper（{WHISPER_MODEL_SIZE}）")
    if has_openai:
        engines.append("OpenAI API")
    print(f"\n🎙️  可用引擎：{', '.join(engines) if engines else '無'}")
    print(f"🍪 瀏覽器：{', '.join(detect_browsers()) or '無'}")

    port = int(os.environ.get("PORT", 8080))
    print(f"\n🌐 http://localhost:{port}")
    print("Ctrl+C 停止\n")
    app.run(host="0.0.0.0", port=port, debug=False)
