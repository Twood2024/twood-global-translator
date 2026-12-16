"""
Configuration & persistent settings for twood全域翻譯助手.
Stored in ~/.twood_global_translator.json (no API keys required when using ADC).
"""

from __future__ import annotations

import json
from pathlib import Path

APP_NAME = "twood全域翻譯助手"
CONFIG_PATH = Path.home() / ".twood_global_translator.json"

MODEL_OPTIONS = [
    ("gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite（最省錢、秒翻）"),
    ("gemini-2.5-flash", "Gemini 2.5 Flash（均衡：文章＋截圖漫畫）"),
    ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite（新一代高速省錢）"),
    ("gemini-3.8-flash", "Gemini 3.8 Flash（推薦主力：聰明度高）"),
    ("gemini-3.1-pro", "Gemini 3.1 Pro（頂級潤飾／複雜日漫）"),
    ("gemini-4-hydrogen", "Gemini 4 Hydrogen（最新世代高速）"),
    ("gemini-4-neon", "Gemini 4 Neon（最新世代高智商旗艦）"),
]

TARGET_LANG_OPTIONS = [
    ("zh-HK", "繁體中文（香港書面語）"),
    ("zh-HK-yue", "廣東話（香港口語，適合漫畫／遊戲）"),
    ("zh-TW", "繁體中文（台灣用語）"),
    ("zh-CN", "簡體中文"),
    ("en", "English（自然英文）"),
    ("ja", "日本語"),
]

ENGLISH_TONE_OPTIONS = [
    ("natural", "自然日常（Discord / 聊天 / 評論）"),
    ("professional", "商務專業（Email / 工作溝通）"),
    ("concise", "極簡俐落（遊戲聊天 / 短訊）"),
    ("academic", "正式書面（論文 / 報告）"),
]

LOCATION_OPTIONS = [
    "global",
    "asia-east1",
    "asia-northeast1",
    "asia-southeast1",
    "us-central1",
]

DEFAULT_CONFIG = {
    "connection_mode": "adc",  # "adc" (local gcloud) | "cloud_gateway" (Cloud Run private gateway)
    "gateway_url": "",
    "gateway_token": "",
    "project_id": "",  # auto-detected from gcloud if empty
    "location": "global",
    "text_model": "gemini-3.8-flash",
    "vision_model": "gemini-3.8-flash",
    "target_lang": "zh-HK",
    "vision_lang": "zh-HK",
    "english_tone": "natural",
    "vision_overlay_mode": "overlay",  # "overlay" | "card"
    "vision_include_sfx": False,
    "vision_max_dim": 1400,
    "custom_prompt": "",
    "always_on_top": True,
    "enable_hotkeys": True,
    "dock_collapsed": False,
    "dock_pos": None,  # [x, y] remembered position of the bottom-right dock
    "last_region": None,  # [left, top, right, bottom] for Alt+R re-translate
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        if CONFIG_PATH.exists():
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
    except Exception:
        pass
    return cfg


def save_config(cfg: dict) -> dict:
    merged = {**DEFAULT_CONFIG, **cfg}
    try:
        CONFIG_PATH.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass
    return merged


def get_lang_prompt(code: str) -> str:
    mapping = {
        "zh-HK": "Traditional Chinese (Hong Kong standard written Chinese, 繁體中文書面語)",
        "zh-HK-yue": "Hong Kong Cantonese colloquial style in Traditional Chinese (香港繁體粵語口語，自然地道)",
        "zh-TW": "Traditional Chinese (Taiwan standard usage, 台灣繁體中文)",
        "zh-CN": "Simplified Chinese (簡體中文)",
        "en": "Natural idiomatic English",
        "ja": "Natural Japanese",
    }
    return mapping.get(code, mapping["zh-HK"])


def get_tone_prompt(tone: str) -> str:
    mapping = {
        "natural": "natural, friendly, idiomatic everyday English as a native speaker would write",
        "professional": "polite, clear, professional business English suitable for emails and work",
        "concise": "short, punchy, casual English suitable for quick chat messages",
        "academic": "formal, precise, well-structured English suitable for reports and essays",
    }
    return mapping.get(tone, mapping["natural"])
