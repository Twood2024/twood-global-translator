"""Unit tests for twood全域翻譯助手."""

import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import APP_NAME, CONFIG_PATH, DEFAULT_CONFIG, get_lang_prompt, get_tone_prompt
from vertex_adc import (
    VertexAdcClient,
    detect_is_mostly_chinese,
    extract_json_from_text,
    normalize_bubbles,
)


class TwoodGlobalTranslatorTests(unittest.TestCase):
    def test_detect_chinese_vs_japanese_and_english(self):
        self.assertTrue(detect_is_mostly_chinese("今天天氣很好，我想去吃點心"))
        self.assertTrue(detect_is_mostly_chinese("幫我查一下呢個 API 點用"))
        self.assertFalse(detect_is_mostly_chinese("Hello, how are you doing today?"))
        self.assertFalse(detect_is_mostly_chinese("今日はいい天気ですね"))
        self.assertFalse(detect_is_mostly_chinese("오늘 날씨가 참 좋네요"))

    def test_extract_json_and_normalize_bubbles(self):
        parsed = extract_json_from_text(
            '```json\n{"bubbles":[{"box_2d":[100,200,400,320],"original":"行くぞ","translation":"出發啦","bg_type":"light"}]}\n```'
        )
        bubbles = normalize_bubbles(parsed["bubbles"])
        self.assertEqual(len(bubbles), 1)
        self.assertEqual(bubbles[0]["translation"], "出發啦")
        self.assertEqual(bubbles[0]["direction"], "vertical")

    def test_vertex_url_validation(self):
        client = VertexAdcClient()
        self.assertEqual(
            client._build_url("example-project-id", "global", "gemini-3.8-flash"),
            "https://aiplatform.googleapis.com/v1/projects/example-project-id/locations/global/publishers/google/models/gemini-3.8-flash:generateContent",
        )
        self.assertEqual(
            client._build_url("example-project-id", "asia-east1", "gemini-2.5-flash"),
            "https://asia-east1-aiplatform.googleapis.com/v1/projects/example-project-id/locations/asia-east1/publishers/google/models/gemini-2.5-flash:generateContent",
        )
        with self.assertRaises(ValueError):
            client._build_url("../evil", "global", "gemini-3.8-flash")
        with self.assertRaises(ValueError):
            client._build_url("example-project-id", "evil.com#", "gemini-3.8-flash")
        self.assertEqual(
            client._build_gateway_url("https://example-gateway.a.run.app/", "global", "gemini-3.8-flash"),
            "https://example-gateway.a.run.app/v1/projects/auto/locations/global/publishers/google/models/gemini-3.8-flash:generateContent",
        )
        with self.assertRaises(ValueError):
            client._build_gateway_url("http://insecure.example.run.app", "global", "gemini-3.8-flash")

    def test_prompts(self):
        self.assertIn("Cantonese", get_lang_prompt("zh-HK-yue"))
        self.assertIn("business English", get_tone_prompt("professional"))

    def test_config_defaults_and_branding(self):
        self.assertEqual(APP_NAME, "twood全域翻譯助手")
        self.assertEqual(CONFIG_PATH.name, ".twood_global_translator.json")
        self.assertEqual(DEFAULT_CONFIG["gateway_url"], "")
        self.assertEqual(DEFAULT_CONFIG["gateway_token"], "")
        self.assertEqual(DEFAULT_CONFIG["project_id"], "")


if __name__ == "__main__":
    unittest.main()
