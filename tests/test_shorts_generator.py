"""
Unit Tests for Institutional Shorts & Reels Video Generator
===========================================================
Verifies:
  • Video generation interface & metadata generation
  • Multi-asset script library coverage (XAUUSD, EURUSD, USDCAD, USDCHF, AUDUSD)
  • Telegram sendVideo handler & payload serialization
  • Interactive /short and /video command handling in contents_bot
"""

import os
import unittest
from unittest.mock import MagicMock, patch
import pandas as pd
import numpy as np

from core.marketing.shorts_generator import (
    generate_trading_short_video,
    INCHART_SCRIPTS,
    _get_system_font,
    render_inchart_replay_charts,
    render_progressive_candle_charts,
)
from core.marketing.contents_bot import (
    send_contents_video,
    setup_contents_bot_commands,
    handle_contents_bot_update
)


class TestShortsGenerator(unittest.TestCase):

    def test_shorts_scripts_coverage(self):
        """Verify all active trading assets have complete short video scripts."""
        expected_assets = ["XAUUSD", "EURUSD", "USDCAD", "USDCHF", "AUDUSD"]
        for asset in expected_assets:
            self.assertIn(asset, INCHART_SCRIPTS)
            config = INCHART_SCRIPTS[asset]
            self.assertIn("title", config)
            self.assertIn("voiceover", config)
            self.assertIn("points", config)
            self.assertIn("ig_caption", config)
            self.assertEqual(len(config["points"]), 5)
            self.assertTrue(len(config["voiceover"]) > 50)
            self.assertIn("#", config["ig_caption"])

    def test_generate_trading_short_video_test_mode(self):
        """Verify fast-path behavior during unit tests."""
        video_bytes, meta = generate_trading_short_video("XAUUSD")
        self.assertIsNotNone(video_bytes)
        self.assertTrue(len(video_bytes) > 0)
        self.assertEqual(meta.get("pair"), "XAUUSD")
        self.assertIn("title", meta)
        self.assertIn("ig_caption", meta)

    def test_render_inchart_replay_charts(self):
        """Verify full-screen in-chart replay rendering across 4 progressive phases."""
        dates = pd.date_range("2026-01-01", periods=60, freq="15min")
        df = pd.DataFrame({
            "open": np.linspace(2650, 2680, 60),
            "high": np.linspace(2652, 2685, 60),
            "low": np.linspace(2648, 2678, 60),
            "close": np.linspace(2651, 2682, 60),
            "volume": [1000] * 60
        }, index=dates)

        charts = render_inchart_replay_charts(df, pair="XAUUSD", direction="LONG", num_bars=55)
        self.assertEqual(len(charts), 5)
        for c in charts:
            self.assertEqual(c.size, (1080, 1650))

    def test_send_contents_video_suppressed(self):
        """Verify send_contents_video is safely suppressed in test mode."""
        dummy_video = b"\x00\x00\x00 ftypmp42\x00\x00\x00\x00test"
        res = send_contents_video("8142877259", dummy_video, caption="Test Video")
        self.assertTrue(res)

    def test_setup_contents_bot_commands(self):
        """Verify Telegram bot menu commands setup."""
        res = setup_contents_bot_commands()
        self.assertTrue(res)

    @patch("core.marketing.contents_bot.send_contents_video")
    @patch("core.marketing.contents_bot.send_contents_message")
    def test_handle_short_slash_command(self, mock_msg, mock_vid):
        """Verify /short and /video commands execute cleanly."""
        mock_msg.return_value = True
        mock_vid.return_value = True

        update = {
            "update_id": 999901,
            "message": {
                "message_id": 501,
                "chat": {"id": "8142877259"},
                "from": {"id": 8142877259},
                "text": "/short xauusd"
            }
        }

        success = handle_contents_bot_update(update)
        self.assertTrue(success)
        mock_vid.assert_called_once()

    @patch("core.marketing.contents_bot.send_contents_video")
    @patch("core.marketing.contents_bot.send_contents_message")
    def test_handle_short_callback_button(self, mock_msg, mock_vid):
        """Verify tapping 'btn_sh_XAUUSD' inline button generates video."""
        mock_msg.return_value = True
        mock_vid.return_value = True

        update = {
            "update_id": 999902,
            "callback_query": {
                "id": "cb_test_902",
                "from": {"id": 8142877259},
                "message": {"chat": {"id": "8142877259"}, "message_id": 502},
                "data": "btn_sh_XAUUSD"
            }
        }

        success = handle_contents_bot_update(update)
        self.assertTrue(success)
        mock_vid.assert_called_once()


    def test_render_progressive_candle_charts(self):
        """Verify bar-by-bar progressive replay chart generation."""
        dates = pd.date_range("2026-01-01", periods=60, freq="15min")
        df = pd.DataFrame({
            "open": np.linspace(2650, 2680, 60),
            "high": np.linspace(2652, 2685, 60),
            "low": np.linspace(2648, 2678, 60),
            "close": np.linspace(2651, 2682, 60),
            "volume": [1000] * 60
        }, index=dates)

        prog_charts, (start_bar, sweep_idx, entry_idx, end_bar) = render_progressive_candle_charts(
            df, pair="XAUUSD", direction="LONG", num_bars=45
        )
        self.assertTrue(len(prog_charts) > 10)
        self.assertIn(start_bar, prog_charts)
        self.assertIn(end_bar, prog_charts)
        for img in prog_charts.values():
            self.assertEqual(img.size, (1080, 1650))

    def test_distinct_analysis_generators(self):
        """Verify separation of Price Action, SMC, and ICT analyses."""
        from core.marketing.contents_bot import (
            generate_pa_analysis,
            generate_smc_analysis,
            generate_ict_analysis
        )
        dates = pd.date_range("2026-01-01", periods=30, freq="15min")
        df = pd.DataFrame({
            "open": np.linspace(1.0800, 1.0850, 30),
            "high": np.linspace(1.0810, 1.0860, 30),
            "low": np.linspace(1.0790, 1.0840, 30),
            "close": np.linspace(1.0805, 1.0855, 30),
            "volume": [500] * 30
        }, index=dates)

        pa_text, pa_sig = generate_pa_analysis("EURUSD", df=df)
        self.assertIn("PURE PRICE ACTION", pa_text)
        self.assertIn("Key Support", pa_text)
        self.assertNotIn("Order Block", pa_text)
        self.assertNotIn("Judas Swing", pa_text)
        self.assertNotIn("Fair Value Gap", pa_text)

        smc_text, smc_sig = generate_smc_analysis("EURUSD", df=df)
        self.assertIn("SMART MONEY CONCEPTS", smc_text)
        self.assertIn("Order Block", smc_text)
        self.assertNotIn("Judas Swing", smc_text)
        self.assertNotIn("Fair Value Gap", smc_text)

        ict_text, ict_sig = generate_ict_analysis("EURUSD", df=df)
        self.assertIn("INNER CIRCLE TRADER", ict_text)
        self.assertIn("Fair Value Gap", ict_text)
        self.assertIn("Draw on Liquidity", ict_text)
        self.assertNotIn("Judas Swing", ict_text)

    @patch("core.marketing.contents_bot.send_contents_photo")
    @patch("core.marketing.contents_bot.send_contents_message")
    def test_handle_methodology_slash_commands(self, mock_msg, mock_photo):
        """Verify /pa, /smc, and /ict slash commands execute cleanly."""
        mock_msg.return_value = True
        mock_photo.return_value = True

        for cmd_name in ("/pa EURUSD", "/smc USDCAD", "/ict USDCHF"):
            update = {
                "update_id": 999910,
                "message": {
                    "message_id": 510,
                    "chat": {"id": "8142877259"},
                    "from": {"id": 8142877259},
                    "text": cmd_name
                }
            }
            success = handle_contents_bot_update(update)
            self.assertTrue(success)

        self.assertEqual(mock_photo.call_count, 3)
        self.assertEqual(mock_msg.call_count, 3)

    @patch("core.marketing.contents_bot.send_contents_video")
    @patch("core.marketing.contents_bot.send_contents_message")
    def test_handle_dedicated_video_slash_commands(self, mock_msg, mock_vid):
        """Verify /pa_video, /smc_video, /ict_video generate respective shorts."""
        mock_msg.return_value = True
        mock_vid.return_value = True

        for cmd_name in ("/pa_video EURUSD", "/smc_video USDCAD", "/ict_video USDCHF"):
            update = {
                "update_id": 999920,
                "message": {
                    "message_id": 520,
                    "chat": {"id": "8142877259"},
                    "from": {"id": 8142877259},
                    "text": cmd_name
                }
            }
            success = handle_contents_bot_update(update)
            self.assertTrue(success)

        self.assertEqual(mock_vid.call_count, 3)


if __name__ == "__main__":
    unittest.main()
