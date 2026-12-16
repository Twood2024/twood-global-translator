# twood全域翻譯助手

Windows 全系統桌面翻譯助手（支援 Google Cloud Vertex AI Gemini 模型），提供：

- **螢幕框選截圖翻譯**（`Alt + Q`）：支援多螢幕與原位氣泡覆蓋／浮動卡片
- **一鍵重翻上次區域**（`Alt + R`）：適合遊戲對話與固定字幕區
- **反白選字翻譯**（`Alt + W`）：游標旁彈出浮動翻譯卡，自動還原剪貼簿
- **輸入框原地替換**（`Alt + E`）：打中文直接原地翻成英文（中英自動判斷）
- **右下角不搶焦點翻譯欄** + **快速雙向翻譯主視窗**（`Alt + Shift + T`）

## 快速開始

1. 環境需求：**Windows 10/11**、**Python 3.10+**、**Pillow**（`pip install pillow`）。
2. 設定連線（二選一）：
   - **本機 gcloud ADC**：執行 `gcloud auth application-default login` 並設定專案 `gcloud config set project <你的專案ID>`。
   - **Cloud Run 個人閘道**：啟動後點主視窗「連線設定」，自行填入你的 HTTPS 閘道網址與私人密鑰。
3. 啟動程式：
   - 顯示終端除錯模式：執行 `start-assistant.bat`
   - 背景無黑窗常駐模式：執行 `start-assistant-silent.vbs`
4. 個人設定儲存於 `~/.twood_global_translator.json`。

詳細安裝、設定、操作與排錯步驟（含 AI 代理自動操作指南），請參閱 [`教學.md`](./教學.md)。

## 安全提醒

請勿將任何 API Key、Cloud Run 個人閘道網址、私人密鑰（`gateway_token`）、gcloud 憑證、`~/.twood_global_translator.json` 或 `error.log` 提交至 GitHub。
