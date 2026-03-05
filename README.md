# YouTube Media Transcript Tool

YouTube 影片處理工具：輸入影片網址後，自動完成截圖、MP3 匯出與語音轉文字（Whisper）。
A lightweight YouTube processing tool that generates screenshots, MP3 audio, and Whisper transcripts from a video URL.

## 功能 Features
- 每 10 秒自動擷取影片截圖（JPG）
- 匯出音訊檔（MP3）
- 產生逐字稿（TXT / SRT / JSON）
- 支援兩種轉錄引擎：
  - `faster-whisper`（本地、免費）
  - `OpenAI Whisper API`（雲端、較高精度）
- 提供簡單 Web UI 與歷史任務列表

## 環境需求 Requirements
- Python 3.10+
- `ffmpeg` / `ffprobe`
- `yt-dlp`
- （可選）`OPENAI_API_KEY`：使用 OpenAI API 時需要

## 安裝與啟動 Quick Start
```bash
cd youtube-media-transcript-tool
chmod +x start.sh
./start.sh
```
啟動後開啟瀏覽器：`http://127.0.0.1:5000`
Open your browser at `http://127.0.0.1:5000` after startup.

## 使用方式 Usage
1. 貼上 YouTube 影片連結
2. 選擇是否啟用逐字稿與引擎
3. 點擊「開始處理」
4. 完成後下載截圖、MP3、逐字稿與文章整理檔

## 輸出位置 Output
所有結果都會存放在：
All generated files are saved under:

```text
output/<task_id>/
```

## 備註 Notes
- 專案使用 Flask，主要程式在 `app.py`。
- 若遇到 YouTube 驗證問題，可設定 `COOKIES_BROWSER` 幫助 `yt-dlp` 讀取瀏覽器 cookies。
