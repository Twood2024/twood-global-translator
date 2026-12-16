"""
Standalone Vertex AI ADC Client for twood全域翻譯助手 (Windows).
Uses official Google Cloud Application Default Credentials (`gcloud`) directly —
no static API keys needed, and automatically caches/refreshes OAuth tokens.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from config import get_lang_prompt, get_tone_prompt

TOKEN_TTL_SECONDS = 45 * 60
GCLOUD_BIN = "gcloud.cmd" if os.name == "nt" else "gcloud"

_PROJECT_RE = re.compile(r"^[a-z][a-z0-9-]{4,30}$")
_LOCATION_RE = re.compile(r"^(global|[a-z]{2,12}-[a-z]{2,12}[0-9])$")
_MODEL_RE = re.compile(r"^[a-zA-Z0-9._-]{3,80}$")


def detect_is_mostly_chinese(text: str) -> bool:
    """Detect whether input text is primarily Chinese (without Japanese kana / Korean hangul)."""
    cleaned = re.sub(r"[\s\d\W_]+", "", text or "", flags=re.UNICODE)
    if not cleaned:
        return False
    cjk = len(re.findall(r"[\u4e00-\u9fff]", cleaned))
    kana = len(re.findall(r"[\u3040-\u30ff]", cleaned))
    hangul = len(re.findall(r"[\uac00-\ud7af]", cleaned))
    if kana > 0 or hangul > 0:
        return False
    return (cjk / len(cleaned)) >= 0.35


def extract_json_from_text(raw: str) -> Any:
    text = (raw or "").strip()
    if not text:
        raise ValueError("模型未回傳內容。")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            pass
    s, e = text.find("{"), text.rfind("}")
    if s != -1 and e > s:
        return json.loads(text[s : e + 1])
    raise ValueError("無法解析模型回傳的 JSON 格式。")


def normalize_bubbles(raw_bubbles: Any) -> list[dict]:
    if not isinstance(raw_bubbles, list):
        return []
    out: list[dict] = []
    for item in raw_bubbles:
        if not isinstance(item, dict):
            continue
        translation = str(item.get("translation") or "").strip()
        if not translation:
            continue
        box = item.get("box_2d")
        if not isinstance(box, list) or len(box) != 4:
            continue
        try:
            ymin, xmin, ymax, xmax = [float(x) for x in box]
        except (TypeError, ValueError):
            continue
        if 0 <= ymin <= 1 and 0 <= xmin <= 1 and ymax <= 1 and xmax <= 1:
            ymin *= 1000
            xmin *= 1000
            ymax *= 1000
            xmax *= 1000
        ymin_i = max(0, min(1000, round(ymin)))
        xmin_i = max(0, min(1000, round(xmin)))
        ymax_i = max(0, min(1000, round(ymax)))
        xmax_i = max(0, min(1000, round(xmax)))
        if ymax_i - ymin_i < 12 or xmax_i - xmin_i < 12:
            continue
        bg_type = item.get("bg_type")
        if bg_type not in ("light", "dark", "sfx"):
            bg_type = "light"
        direction = item.get("direction")
        if direction not in ("vertical", "horizontal"):
            direction = "vertical" if (ymax_i - ymin_i) > (xmax_i - xmin_i) * 1.45 else "horizontal"
        out.append(
            {
                "box_2d": [ymin_i, xmin_i, ymax_i, xmax_i],
                "original": str(item.get("original") or "").strip(),
                "translation": translation,
                "bg_type": bg_type,
                "direction": direction,
            }
        )
    return out


class VertexAdcClient:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._token: str | None = None
        self._token_at: float = 0.0
        self._project_cache: str | None = None

    def _run_gcloud(self, args: list[str]) -> str:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            [GCLOUD_BIN, *args],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=creationflags,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(err or f"執行 gcloud {' '.join(args)} 失敗")
        return proc.stdout.strip()

    def get_access_token(self, force_refresh: bool = False) -> str:
        with self._lock:
            now = time.time()
            if not force_refresh and self._token and (now - self._token_at) < TOKEN_TTL_SECONDS:
                return self._token
            try:
                token = self._run_gcloud(["auth", "application-default", "print-access-token"])
            except Exception:
                token = self._run_gcloud(["auth", "print-access-token"])
            if not token:
                raise RuntimeError("無法取得 Google Cloud ADC 憑證，請先執行 gcloud auth application-default login。")
            self._token = token
            self._token_at = now
            return token

    def get_project_id(self, configured: str = "") -> str:
        proj = (configured or "").strip()
        if proj:
            return proj
        with self._lock:
            if self._project_cache:
                return self._project_cache
            proj = self._run_gcloud(["config", "get-value", "project"])
            if proj and proj != "(unset)":
                self._project_cache = proj
                return proj
        raise RuntimeError("找不到 GCP Project ID，請先在設定頁填寫或執行 gcloud config set project。")

    def _build_url(self, project_id: str, location: str, model_id: str) -> str:
        loc = (location or "global").strip() or "global"
        if not _PROJECT_RE.match(project_id):
            raise ValueError(f"無效的 GCP Project ID：{project_id}")
        if not _LOCATION_RE.match(loc):
            raise ValueError(f"無效的 Vertex AI Region：{loc}")
        if not _MODEL_RE.match(model_id):
            raise ValueError(f"無效的模型 ID：{model_id}")
        host = "https://aiplatform.googleapis.com" if loc == "global" else f"https://{loc}-aiplatform.googleapis.com"
        return f"{host}/v1/projects/{project_id}/locations/{loc}/publishers/google/models/{model_id}:generateContent"

    def _build_gateway_url(self, gateway_url: str, location: str, model_id: str) -> str:
        base = (gateway_url or "").strip().rstrip("/")
        if not (base.startswith("https://") or base.startswith("http://127.0.0.1") or base.startswith("http://localhost")):
            raise ValueError("Cloud Run 個人閘道網址必須以 https:// 開頭。")
        loc = (location or "global").strip() or "global"
        if not _LOCATION_RE.match(loc):
            raise ValueError(f"無效的 Vertex AI Region：{loc}")
        if not _MODEL_RE.match(model_id):
            raise ValueError(f"無效的模型 ID：{model_id}")
        return f"{base}/v1/projects/auto/locations/{loc}/publishers/google/models/{model_id}:generateContent"

    def check_gateway_health(self, gateway_url: str, gateway_token: str) -> dict:
        base = (gateway_url or "").strip().rstrip("/")
        token = (gateway_token or "").strip()
        if not base or not token:
            raise ValueError("請填寫 Cloud Run 網址與私人密鑰。")
        if not (base.startswith("https://") or base.startswith("http://127.0.0.1") or base.startswith("http://localhost")):
            raise ValueError("Cloud Run 個人閘道網址必須以 https:// 開頭。")
        req = urllib.request.Request(
            f"{base}/health",
            method="GET",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _post_vertex(self, cfg: dict, model_id: str, payload: dict) -> dict:
        location = cfg.get("location", "global")
        body_bytes = json.dumps(payload).encode("utf-8")

        if cfg.get("connection_mode") == "cloud_gateway":
            token = (cfg.get("gateway_token") or "").strip()
            if not token:
                raise RuntimeError("尚未填寫 Cloud Run 個人閘道私人密鑰，請點「連線設定」填寫。")
            url = self._build_gateway_url(cfg.get("gateway_url", ""), location, model_id)
            req = urllib.request.Request(
                url,
                data=body_bytes,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {token}",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as err:
                detail = err.read().decode("utf-8", errors="replace")
                try:
                    msg = json.loads(detail).get("error", {}).get("message", detail)
                except Exception:
                    msg = detail
                raise RuntimeError(f"Cloud Run 閘道錯誤 ({err.code})：{msg}") from err

        project_id = self.get_project_id(cfg.get("project_id", ""))
        url = self._build_url(project_id, location, model_id)

        def send(force_refresh: bool) -> dict:
            token = self.get_access_token(force_refresh)
            req = urllib.request.Request(
                url,
                data=body_bytes,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {token}",
                    "x-goog-user-project": project_id,
                },
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))

        try:
            return send(False)
        except urllib.error.HTTPError as err:
            if err.code == 401:
                return send(True)
            detail = err.read().decode("utf-8", errors="replace")
            try:
                msg = json.loads(detail).get("error", {}).get("message", detail)
            except Exception:
                msg = detail
            raise RuntimeError(f"Vertex AI 錯誤 ({err.code})：{msg}") from err

    @staticmethod
    def _extract_text(response_json: dict) -> str:
        candidates = response_json.get("candidates") or []
        if not candidates:
            raise RuntimeError("Vertex AI 未回傳任何翻譯結果。")
        parts = candidates[0].get("content", {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts).strip()
        if not text:
            reason = candidates[0].get("finishReason", "UNKNOWN")
            raise RuntimeError(f"模型未輸出文字（原因：{reason}）。")
        return text

    @staticmethod
    def _safety_settings() -> list[dict]:
        return [
            {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_ONLY_HIGH"},
            {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_ONLY_HIGH"},
            {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_ONLY_HIGH"},
            {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_ONLY_HIGH"},
        ]

    def translate_text(
        self,
        text: str,
        cfg: dict,
        direction: str = "auto",  # "auto" | "to_target" | "to_english"
    ) -> dict:
        """
        Translate text with smart auto-direction:
        - direction="auto": Chinese -> English (with chosen tone), Non-Chinese -> target_lang
        - direction="to_english": Always translate into natural English (with chosen tone)
        - direction="to_target": Always translate into cfg["target_lang"]
        """
        src = (text or "").strip()
        if not src:
            raise ValueError("沒有可翻譯的文字。")

        is_zh = detect_is_mostly_chinese(src)
        if direction == "to_english" or (direction == "auto" and is_zh and cfg.get("target_lang", "zh-HK").startswith("zh")):
            tone_desc = get_tone_prompt(cfg.get("english_tone", "natural"))
            target_label = "English"
            system_text = (
                f"You are an expert bilingual translator and editor.\n"
                f"Translate the user's input into {tone_desc}.\n"
                f"Rules:\n"
                f"1. Output ONLY the final English translation, with NO explanations, quotes, or markdown wrappers.\n"
                f"2. Preserve line breaks, emoji, code tokens, names, and intent naturally.\n"
                f"3. If the user writes Cantonese or Hong Kong slang, capture its true meaning and tone naturally in English."
            )
        else:
            lang_name = get_lang_prompt(cfg.get("target_lang", "zh-HK"))
            target_label = cfg.get("target_lang", "zh-HK")
            system_text = (
                f"You are an expert literary and technical translator.\n"
                f"Translate the user's input into {lang_name}.\n"
                f"Rules:\n"
                f"1. Output ONLY the final translation, with NO explanations, quotes, or markdown wrappers.\n"
                f"2. Keep it natural, accurate, and preserve line breaks and technical identifiers."
            )

        extra = (cfg.get("custom_prompt") or "").strip()
        if extra:
            system_text += f"\n\nAdditional user instructions:\n{extra}"

        model_id = cfg.get("text_model", "gemini-3.8-flash")
        payload = {
            "systemInstruction": {"role": "system", "parts": [{"text": system_text}]},
            "contents": [{"role": "user", "parts": [{"text": src}]}],
            "generationConfig": {"temperature": 0.25},
            "safetySettings": self._safety_settings(),
        }
        resp = self._post_vertex(cfg, model_id, payload)
        translation = self._extract_text(resp)
        usage = resp.get("usageMetadata") or {}
        return {
            "translation": translation,
            "target_label": target_label,
            "model": model_id,
            "tokens": (usage.get("promptTokenCount", 0) or 0) + (usage.get("candidatesTokenCount", 0) or 0),
        }

    def translate_image(self, pil_image: Any, cfg: dict) -> dict:
        """
        OCR + translate a PIL screenshot (local manga, PDF, game dialogue, subtitle, UI).
        Returns structured bubbles with 0-1000 box_2d coordinates plus concatenated summary text.
        """
        max_dim = int(cfg.get("vision_max_dim") or 1400)
        img = pil_image.convert("RGB")
        w, h = img.size
        longest = max(w, h)
        if longest > max_dim:
            scale = max_dim / longest
            img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))))

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=86)
        b64_data = base64.b64encode(buf.getvalue()).decode("ascii")

        lang_name = get_lang_prompt(cfg.get("vision_lang") or cfg.get("target_lang", "zh-HK"))
        sfx_rule = (
            "Also detect prominent sound effects (SFX) and set bg_type='sfx'."
            if cfg.get("vision_include_sfx")
            else "Focus on speech bubbles, narration, subtitles, dialogue boxes, and readable text. Skip minor decorative SFX."
        )
        system_text = (
            f"You are a professional manga, game, PDF, and screen translator.\n"
            f"Detect ALL readable text blocks, speech bubbles, subtitles, or UI captions in the screenshot and translate each into natural {lang_name}.\n"
            f"Rules:\n"
            f"1. Group lines belonging to the same bubble/paragraph/dialogue box into ONE entry.\n"
            f"2. Return box_2d as [ymin, xmin, ymax, xmax] integers normalized 0-1000.\n"
            f"3. Order entries in natural reading order (right-to-left for Japanese vertical manga; top-to-bottom left-to-right for Western/UI/subtitles).\n"
            f"4. Set bg_type to 'light', 'dark', or 'sfx', and direction to 'vertical' or 'horizontal'.\n"
            f"5. {sfx_rule}\n"
            f"6. If there is no readable text, return {{\"bubbles\": []}}."
        )
        extra = (cfg.get("custom_prompt") or "").strip()
        if extra:
            system_text += f"\n\nAdditional user instructions:\n{extra}"

        model_id = cfg.get("vision_model", "gemini-3.8-flash")
        payload = {
            "systemInstruction": {"role": "system", "parts": [{"text": system_text}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"inlineData": {"mimeType": "image/jpeg", "data": b64_data}},
                        {"text": f"Detect and translate all text in this screenshot into {lang_name}. Return JSON with key 'bubbles'."},
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0.15,
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "bubbles": {
                            "type": "ARRAY",
                            "items": {
                                "type": "OBJECT",
                                "properties": {
                                    "box_2d": {
                                        "type": "ARRAY",
                                        "items": {"type": "INTEGER"},
                                    },
                                    "original": {"type": "STRING"},
                                    "translation": {"type": "STRING"},
                                    "direction": {
                                        "type": "STRING",
                                        "enum": ["vertical", "horizontal"],
                                    },
                                    "bg_type": {
                                        "type": "STRING",
                                        "enum": ["light", "dark", "sfx"],
                                    },
                                },
                                "required": ["box_2d", "translation"],
                            },
                        }
                    },
                    "required": ["bubbles"],
                },
            },
            "safetySettings": self._safety_settings(),
        }

        resp = self._post_vertex(cfg, model_id, payload)
        raw_text = self._extract_text(resp)
        parsed = extract_json_from_text(raw_text)
        bubbles = normalize_bubbles(parsed.get("bubbles") if isinstance(parsed, dict) else parsed)
        usage = resp.get("usageMetadata") or {}
        return {
            "bubbles": bubbles,
            "model": model_id,
            "tokens": (usage.get("promptTokenCount", 0) or 0) + (usage.get("candidatesTokenCount", 0) or 0),
        }
