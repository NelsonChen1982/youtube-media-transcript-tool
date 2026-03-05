# YouTube Media Transcript Tool

[繁體中文](#繁體中文) | [English](#english)

---

## 繁體中文

YouTube 影片處理工具：輸入影片網址後，自動完成截圖、MP3 匯出與語音轉文字（Whisper）。

### 功能
- 每 10 秒自動擷取影片截圖（JPG）
- 匯出音訊檔（MP3）
- 產生逐字稿（TXT / SRT / JSON）
- 支援兩種轉錄引擎：
  - `faster-whisper`（本地、免費）
  - `OpenAI Whisper API`（雲端、較高精度）
- 提供簡單 Web UI 與歷史任務列表

### 環境需求
- Python 3.10+
- macOS: Homebrew
- `ffmpeg` / `ffprobe`
- `deno`
- `yt-dlp`
- （可選）`OPENAI_API_KEY`：使用 OpenAI API 時需要

### macOS 安裝（Homebrew）
```bash
# 安裝 Homebrew（若尚未安裝）
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# 安裝系統工具
brew install ffmpeg deno
```

### 快速啟動（macOS / Linux）
```bash
cd youtube-media-transcript-tool
chmod +x start.sh
./start.sh
```
啟動後開啟瀏覽器：`http://127.0.0.1:5000`

### 使用 OpenAI API Key 啟動（可選）
```bash
cd youtube-media-transcript-tool
export OPENAI_API_KEY="sk-xxxx"
./start.sh
```
若不設定 `OPENAI_API_KEY`，前端會只保留 `faster-whisper`。

### Windows 安裝與啟動（不需要 brew）
`brew` 只在 `start.sh` 的 macOS/Linux 流程中使用。Windows 可直接用下面步驟：

1. 安裝必要工具（PowerShell）：
```powershell
winget install -e --id Python.Python.3.11
winget install -e --id Gyan.FFmpeg
winget install -e --id DenoLand.Deno
```
2. 建立虛擬環境並安裝依賴：
```powershell
cd youtube-media-transcript-tool
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install --upgrade yt-dlp
```
3. 啟動：
```powershell
# 可選：先設定 OpenAI API Key
# $env:OPENAI_API_KEY = "sk-xxxx"
python app.py
```
4. 開啟瀏覽器：`http://127.0.0.1:5000`

### 使用方式
1. 貼上 YouTube 影片連結
2. 選擇是否啟用逐字稿與引擎
3. 點擊「開始處理」
4. 完成後下載截圖、MP3、逐字稿與文章整理檔

### 輸出位置
```text
output/<task_id>/
```

### 備註
- 專案使用 Flask，主要程式在 `app.py`。
- 若遇到 YouTube 驗證問題，可設定 `COOKIES_BROWSER` 幫助 `yt-dlp` 讀取瀏覽器 cookies。

---

## English

A lightweight YouTube processing tool that generates screenshots, MP3 audio, and Whisper transcripts from a video URL.

### Features
- Capture video screenshots every 10 seconds (JPG)
- Export audio as MP3
- Generate transcripts in TXT / SRT / JSON
- Two transcription engines:
  - `faster-whisper` (local, free)
  - `OpenAI Whisper API` (cloud, higher accuracy)
- Simple web UI with task history

### Requirements
- Python 3.10+
- macOS: Homebrew
- `ffmpeg` / `ffprobe`
- `deno`
- `yt-dlp`
- (Optional) `OPENAI_API_KEY` for OpenAI API transcription

### macOS Setup (Homebrew)
```bash
# Install Homebrew (if needed)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# Install required tools
brew install ffmpeg deno
```

### Quick Start (macOS / Linux)
```bash
cd youtube-media-transcript-tool
chmod +x start.sh
./start.sh
```
Then open: `http://127.0.0.1:5000`

### Run with OpenAI API Key (Optional)
```bash
cd youtube-media-transcript-tool
export OPENAI_API_KEY="sk-xxxx"
./start.sh
```
Without `OPENAI_API_KEY`, only `faster-whisper` will be available in UI.

### Windows Setup (No Homebrew Required)
`brew` is only used in the `start.sh` flow for macOS/Linux. On Windows, use this:

1. Install dependencies (PowerShell):
```powershell
winget install -e --id Python.Python.3.11
winget install -e --id Gyan.FFmpeg
winget install -e --id DenoLand.Deno
```
2. Create virtual env and install packages:
```powershell
cd youtube-media-transcript-tool
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install --upgrade yt-dlp
```
3. Run app:
```powershell
# Optional: set OpenAI API key first
# $env:OPENAI_API_KEY = "sk-xxxx"
python app.py
```
4. Open: `http://127.0.0.1:5000`

### Usage
1. Paste a YouTube video URL
2. Choose transcription option and engine
3. Click start
4. Download screenshots, MP3, transcript, and generated article files

### Output Directory
```text
output/<task_id>/
```
