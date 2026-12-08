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
        res = send_contents_video("8142877259", dummy_video, caption="Test Video", bot_token="9196801543:TEST_DUMMY")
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
            self.assertEqual(img.size, (1080, 1620))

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

    def test_select_dynamic_market_pair_anti_repetition(self):
        """Verify dynamic pair selection NEVER repeats consecutive pairs across 10 sequential calls."""
        from core.marketing.contents_bot import select_dynamic_market_pair, ACTIVE_PAIRS
        selected_sequence = []
        for _ in range(10):
            pair = select_dynamic_market_pair()
            self.assertIn(pair, ACTIVE_PAIRS)
            if selected_sequence:
                self.assertNotEqual(pair, selected_sequence[-1], f"Consecutive repeat detected: {pair} followed {selected_sequence[-1]}")
            selected_sequence.append(pair)

        # Confirm universe diversity: at least 4 distinct assets picked across 10 calls
        unique_assets = set(selected_sequence)
        self.assertGreaterEqual(len(unique_assets), 4)

    @patch("core.marketing.contents_bot.get_latest_active_trade")
    def test_select_dynamic_market_pair_active_trade(self, mock_active):
        """Verify dynamic pair selection prioritizes open active trade when available."""
        from core.marketing.contents_bot import select_dynamic_market_pair
        mock_active.return_value = {
            "pair": "USDCAD",
            "direction": "LONG",
            "entry": 1.3650,
            "stop_loss": 1.3620,
            "take_profit": 1.3695
        }
        # Reset history so USDCAD isn't disqualified as last_featured
        from core.marketing import contents_bot
        contents_bot._RECENT_PAIRS_HISTORY = ["EURUSD"]
        chosen = select_dynamic_market_pair()
        self.assertEqual(chosen, "USDCAD")

    @patch("core.marketing.contents_bot.send_contents_video")
    @patch("core.marketing.contents_bot.send_contents_photo")
    @patch("core.marketing.contents_bot.send_contents_message")
    @patch.dict(os.environ, {"TELEGRAM_CHAT_ID": "8142877259"})
    def test_dispatch_automated_market_content_renders_trade_video(self, mock_msg, mock_photo, mock_vid):
        """Verify dispatch_automated_market_content automatically triggers video short for real bot trade."""
        from core.marketing.contents_bot import dispatch_automated_market_content
        mock_msg.return_value = True
        mock_photo.return_value = True
        mock_vid.return_value = True

        trade = {
            "pair": "EURUSD",
            "direction": "SHORT",
            "entry": 1.08500,
            "stop_loss": 1.08750,
            "take_profit": 1.08125,
            "timeframe": "15M"
        }

        res = dispatch_automated_market_content(trade, event_type="SIGNAL")
        self.assertTrue(res)
        self.assertEqual(mock_photo.call_count, 1)
        self.assertGreaterEqual(mock_msg.call_count, 1)
        self.assertEqual(mock_vid.call_count, 1)
        args, kwargs = mock_vid.call_args
        self.assertEqual(args[0], "8142877259")
        self.assertIn("EUR/USD (SHORT)", kwargs.get("caption", ""))

    @patch("core.marketing.contents_bot.handle_contents_bot_update")
    def test_dispatch_updates_batch_advances_offset_on_error(self, mock_handle):
        """Verify failed update handler does NOT stall Telegram update_id offset."""
        from core.marketing.contents_bot import _dispatch_updates_batch
        mock_handle.side_effect = [FileNotFoundError("ffmpeg missing"), True]
        updates = [
            {"update_id": 1001, "message": {"text": "/short"}},
            {"update_id": 1002, "message": {"text": "/help"}},
        ]
        next_offset = _dispatch_updates_batch(updates, bot_token="dummy", offset=None)
        self.assertEqual(next_offset, 1003)
        self.assertEqual(mock_handle.call_count, 2)

    def test_find_winning_setup_never_picks_sl_hit_and_blocks_losses(self):
        """Verify Shorts generator selects genuine TP-hit setups and blocks LOSS trades."""
        from core.marketing.shorts_generator import _find_winning_setup_in_df

        dates = pd.date_range("2026-01-01", periods=60, freq="15min")
        # Realistic swing high liquidity sweep around bar 30 followed by clean SHORT 1:1.50R drop
        closes = np.concatenate([
            np.linspace(1.0980, 1.1020, 30),
            np.array([1.1035, 1.1015, 1.1005, 1.0998, 1.0992]),
            np.linspace(1.0988, 1.0860, 25),
        ])
        df_down = pd.DataFrame({
            "open": closes + 0.0002,
            "high": closes + 0.0006,
            "low": closes - 0.0004,
            "close": closes,
            "volume": [1000] * 60,
        }, index=dates)

        winner = _find_winning_setup_in_df(df_down, "EURUSD", preferred_direction="LONG")
        self.assertIsNotNone(winner)
        self.assertEqual(winner["direction"], "SHORT")
        self.assertTrue(winner["tp_reached"])

        # Loss trades must never generate a Short
        v_loss, meta_loss = generate_trading_short_video(
            pair="EURUSD",
            style="smc",
            trade={"pair": "EURUSD", "direction": "LONG", "outcome": "LOSS", "realized_r": -1.0},
        )
        self.assertIsNone(v_loss)
        self.assertEqual(meta_loss, {})

    def test_script_direction_override_matches_chart(self):
        """Verify voiceover, title, and points flip cleanly when winning setup is opposite direction."""
        from core.marketing.shorts_generator import get_script_for_pair_and_style

        cfg_short = get_script_for_pair_and_style("EURUSD", style="smc", direction="SHORT")
        self.assertEqual(cfg_short["direction"], "SHORT")
        self.assertIn("SUPPLY", cfg_short["title"])
        self.assertIn("buy-side", cfg_short["voiceover"].lower())
        self.assertIn("SHORT", cfg_short["ig_caption"])

        cfg_long = get_script_for_pair_and_style("USDCHF", style="ict", direction="LONG")
        self.assertEqual(cfg_long["direction"], "LONG")
        self.assertIn("BULLISH", cfg_long["title"])
        self.assertIn("sell-side", cfg_long["voiceover"].lower())

        cfg_jpy = get_script_for_pair_and_style("USDJPY", style="smc", direction="LONG")
        self.assertIn("USD/JPY", cfg_jpy["title"])
        self.assertNotIn("GOLD", cfg_jpy["title"])
        self.assertIn("#USDJPY", cfg_jpy["ig_caption"])

    def test_humanize_voiceover_and_natural_voice_profile(self):
        """Verify natural conversational voice profile and spoken acronym expansion."""
        from core.marketing.shorts_generator import PRIMARY_NEURAL_VOICE, _humanize_voiceover_text

        self.assertEqual(PRIMARY_NEURAL_VOICE, "en-US-AndrewMultilingualNeural")
        spoken = _humanize_voiceover_text("Look at EUR/USD. Wait for FVG after SSL sweep.")
        self.assertIn("Euro Dollar", spoken)
        self.assertIn("Fair Value Gap", spoken)
        self.assertIn("sell-side liquidity", spoken)

    @patch("core.marketing.contents_bot.edit_contents_message", return_value=True)
    @patch("core.marketing.contents_bot.send_contents_message", return_value=True)
    def test_contents_bot_step_by_step_comment_wizard(self, mock_send, mock_edit):
        """Verify /comment interactive wizard steps and live-data comment builder."""
        from core.marketing.contents_bot import (
            build_live_youtube_comments,
            handle_contents_bot_update,
        )

        # Step 1: /comment command opens pair selection keyboard
        ok = handle_contents_bot_update({"message": {"chat": {"id": 123}, "text": "/comment"}}, bot_token="tok")
        self.assertTrue(ok)
        self.assertIn("Step 1/3", mock_send.call_args[0][1])

        # Step 2 & 3: inline callbacks progress pair -> timeframe -> timeline -> comments
        handle_contents_bot_update(
            {"callback_query": {"id": "cb1", "data": "cmt_pair_EURUSD", "message": {"message_id": 10, "chat": {"id": 123}}}},
            bot_token="tok",
        )
        self.assertIn("Step 2/3", mock_edit.call_args[0][2])

        handle_contents_bot_update(
            {"callback_query": {"id": "cb2", "data": "cmt_tf_EURUSD_15M", "message": {"message_id": 10, "chat": {"id": 123}}}},
            bot_token="tok",
        )
        self.assertIn("Step 3/3", mock_edit.call_args[0][2])

        dates = pd.date_range("2026-01-01", periods=30, freq="15min")
        df_live = pd.DataFrame({
            "open": np.linspace(1.0900, 1.0940, 30),
            "high": np.linspace(1.0905, 1.0945, 30),
            "low": np.linspace(1.0895, 1.0935, 30),
            "close": np.linspace(1.0902, 1.0942, 30),
        }, index=dates)
        res = build_live_youtube_comments("EURUSD", "15M", "today-ny", candle_df=df_live, variant=0)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["comments"]), 2)
        self.assertIn("EUR/USD", res["comments"][0])
        self.assertIn("15M", res["comments"][0])
        self.assertIn("NY session", res["comments"][0])
        self.assertIn("pip range", res["comments"][0])
        res2 = build_live_youtube_comments("EURUSD", "15M", "today-ny", candle_df=df_live, variant=1)
        self.assertNotEqual(res["comments"][0], res2["comments"][0])

    def test_phase1_kinetic_captions_and_hook_banner(self):
        """Phase 1: Verify WordBoundary & fallback kinetic caption chunking and clean rendering."""
        from PIL import Image, ImageDraw
        from core.marketing.shorts_generator import (
            _build_kinetic_caption_chunks,
            _draw_kinetic_caption,
            _draw_hook_banner,
            _get_system_font,
        )

        # 1. Exact WordBoundary timings
        timings = [
            (0.0, 0.3, "Ninety"),
            (0.3, 0.6, "percent"),
            (0.6, 0.9, "got"),
            (0.9, 1.3, "trapped"),
            (1.3, 1.6, "here."),
        ]
        chunks = _build_kinetic_caption_chunks("Ninety percent got trapped here.", 2.0, word_timings=timings)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertLess(chunks[0][0], chunks[0][1])

        # 2. Proportional fallback when word_timings is empty
        fallback_chunks = _build_kinetic_caption_chunks("Clean liquidity sweep into take profit.", 4.0, word_timings=None)
        self.assertGreaterEqual(len(fallback_chunks), 2)
        self.assertAlmostEqual(fallback_chunks[-1][1], 4.0, places=2)

        # 3. Clean PIL rendering without exceptions
        canvas = Image.new("RGB", (1080, 1920), color=(13, 17, 23))
        draw = ImageDraw.Draw(canvas)
        _draw_hook_banner(draw, "90% GOT TRAPPED ON EUR/USD", 1080, 175, _get_system_font(30, bold=True))
        _draw_kinetic_caption(draw, "90% GOT TRAPPED", 1080, 1590, _get_system_font(44, bold=True))

    def test_phase2_subtle_camera_zoom_seamless_loop(self):
        """Phase 2: Verify camera zoom preserves (1080, 1620) and returns 1.00x at start/end for seamless looping."""
        from PIL import Image
        from core.marketing.shorts_generator import _apply_subtle_camera_zoom

        img = Image.new("RGB", (1080, 1620), color=(20, 25, 35))
        start_img = _apply_subtle_camera_zoom(img, 0.0)
        mid_img = _apply_subtle_camera_zoom(img, 0.5)
        end_img = _apply_subtle_camera_zoom(img, 1.0)

        self.assertEqual(start_img.size, (1080, 1620))
        self.assertEqual(mid_img.size, (1080, 1620))
        self.assertEqual(end_img.size, (1080, 1620))
        self.assertIs(start_img, img)
        self.assertIs(end_img, img)

    def test_phase3_viral_format_rotation(self):
        """Phase 3: Verify all 4 balanced engagement angles and 16 distinct strategy topics rotate cleanly."""
        from core.marketing.shorts_generator import (
            STRATEGY_TOPIC_POOL,
            VIRAL_FORMAT_MODES,
            apply_viral_format_to_script,
            get_script_for_pair_and_style,
        )

        self.assertGreaterEqual(len(STRATEGY_TOPIC_POOL), 16)
        base = get_script_for_pair_and_style("EURUSD", style="ict", direction="SHORT")
        titles = set()
        hooks = set()
        for idx, fmt in enumerate(VIRAL_FORMAT_MODES):
            topic = STRATEGY_TOPIC_POOL[idx]
            adapted = apply_viral_format_to_script(
                base, "EURUSD", style="ict", format_mode=fmt, strategy_topic=topic
            )
            self.assertEqual(adapted["format_mode"], fmt)
            self.assertEqual(adapted["topic_key"], topic["key"])
            self.assertIn(topic["name"], adapted["voiceover"])
            titles.add(adapted["title"])
            hooks.add(adapted["hook_banner"])
        self.assertEqual(len(titles), 4)
        self.assertEqual(len(hooks), 4)

    @patch("core.marketing.shorts_generator._apply_subtle_camera_zoom", side_effect=lambda img, _p: img)
    @patch("core.marketing.shorts_generator.render_progressive_candle_charts")
    @patch("core.marketing.shorts_generator.shutil.which", side_effect=lambda cmd: f"/usr/bin/{cmd}")
    @patch("core.marketing.shorts_generator.subprocess.Popen")
    def test_shorts_ffmpeg_popen_cleanup_on_timeout(self, mock_popen, _mock_which, mock_render, _mock_zoom):
        """AUD-17: Verify timed-out ffmpeg process is killed and stdin is closed cleanly."""
        import subprocess
        import sys
        from PIL import Image
        from core.marketing import shorts_generator

        mock_render.return_value = ({25: Image.new("RGB", (1080, 1620), color=(20, 25, 35))}, (25, 30, 35, 45))

        fake_stdin = MagicMock()
        fake_stdin.closed = False
        fake_proc = MagicMock()
        fake_proc.stdin = fake_stdin
        fake_proc.poll.return_value = None
        fake_proc.wait.side_effect = [subprocess.TimeoutExpired(cmd="ffmpeg", timeout=120), 0]
        mock_popen.return_value = fake_proc

        dates = pd.date_range("2026-01-01", periods=50, freq="15min")
        df = pd.DataFrame({
            "Open": np.linspace(1.080, 1.090, 50),
            "High": np.linspace(1.081, 1.091, 50),
            "Low": np.linspace(1.079, 1.089, 50),
            "Close": np.linspace(1.0805, 1.0905, 50),
            "Volume": np.ones(50) * 100,
        }, index=dates)

        saved_pytest_mod = sys.modules.pop("pytest", None)
        saved_pytest_env = os.environ.pop("PYTEST_CURRENT_TEST", None)
        try:
            video_bytes, meta = shorts_generator.generate_trading_short_video(
                pair="EURUSD",
                voice_enabled=False,
                candle_df=df,
                style="ict",
                trade={"pair": "EURUSD", "direction": "LONG", "entry": 1.085, "stop_loss": 1.0828, "take_profit": 1.0883},
            )
        finally:
            if saved_pytest_mod is not None:
                sys.modules["pytest"] = saved_pytest_mod
            if saved_pytest_env is not None:
                os.environ["PYTEST_CURRENT_TEST"] = saved_pytest_env

        self.assertIsNone(video_bytes)
        self.assertEqual(meta, {})
        fake_proc.kill.assert_called()
        fake_stdin.close.assert_called()

    def test_progressive_charts_anchor_projection_to_trade_timestamp(self):
        """Verify progressive shorts charts anchor entry_idx to trade opened_at timestamp."""
        dates = pd.date_range("2026-12-03 00:00", periods=60, freq="15min", tz="UTC")
        closes = np.linspace(0.8480, 0.8540, 60)
        df = pd.DataFrame({
            "time": dates,
            "open": closes - 0.0001,
            "high": closes + 0.0004,
            "low": closes - 0.0004,
            "close": closes,
            "volume": [1000] * 60,
        }, index=dates)

        trade = {
            "pair": "USDCHF",
            "direction": "LONG",
            "entry": float(closes[40]),
            "stop_loss": float(closes[40] - 0.0020),
            "take_profit": float(closes[40] + 0.0030),
            "opened_at": dates[40].isoformat(),
            "outcome": "WIN",
            "realized_r": 1.50,
        }
        prog_charts, (start_bar, sweep_idx, entry_idx, end_bar) = render_progressive_candle_charts(
            df, pair="USDCHF", direction="LONG", num_bars=45, style="ict", trade=trade
        )
        self.assertLess(sweep_idx, entry_idx)
        self.assertIn(start_bar, prog_charts)
        self.assertIn(end_bar, prog_charts)
        for img in prog_charts.values():
            self.assertEqual(img.size, (1080, 1620))

    def test_all_archetype_voiceovers_complete_endings_and_fast_sweep_hook(self):
        """All archetypes must have complete voiceover CTAs (no '...' or Telegram plugs) and fast 0-2s sweep pacing."""
        import inspect
        from core.marketing.content_curriculum import ALL_PLAYLISTS, get_next_unposted_topic_for_playlist
        from core.marketing.shorts_generator import (
            apply_viral_format_to_script,
            generate_trading_short_video,
            get_script_for_pair_and_style,
        )

        src = inspect.getsource(generate_trading_short_video)
        self.assertIn("(0.00, 0.10, start_bar, min(end_bar, sweep_idx + 1))", src)

        for playlist in ALL_PLAYLISTS:
            topic = get_next_unposted_topic_for_playlist(playlist, [])
            base = get_script_for_pair_and_style(topic["pair"], style=topic["methodology"], direction="LONG")
            adapted = apply_viral_format_to_script(base, topic["pair"], style=topic["methodology"], strategy_topic=topic)
            vo = adapted["voiceover"].strip()
            self.assertFalse(vo.endswith("..."), f"Truncated voiceover in {playlist}: {vo}")
            self.assertNotIn("telegram", vo.lower(), f"Telegram plug in audio for {playlist}: {vo}")
            self.assertTrue(
                any(k in vo.lower() for k in ("double-tap", "tap like", "tap heart", "comment", "subscribe")),
                f"Missing engagement CTA in {playlist}: {vo}",
            )

        for fmt in ("instagram_5k_journal", "quant_insight", "chart_quiz", "challenge_diary"):
            base = get_script_for_pair_and_style("EURUSD", style="ict", direction="SHORT")
            adapted = apply_viral_format_to_script(base, "EURUSD", style="ict", format_mode=fmt)
            vo = adapted["voiceover"].strip()
            cta = (adapted.get("cta_banner") or "").lower()
            self.assertFalse(vo.endswith("..."), f"Truncated voiceover for {fmt}: {vo}")
            self.assertNotIn("telegram", vo.lower(), f"Telegram plug in audio for {fmt}: {vo}")
            for bad_cta in ("did you call it", "if you spotted it", "agree with this entry", "would you wait for this"):
                self.assertNotIn(bad_cta, vo.lower())
                self.assertNotIn(bad_cta, cta)

    def test_5k_journal_voiceover_clean_no_repetition_and_natural_tts_expansion(self):
        """$5K Journal narration must be clean, concise, free of duplicated $5K/pair phrases, and normalize TTS terms."""
        from core.marketing.content_curriculum import CURRICULUM_TOPICS, PLAYLIST_BOT_JOURNAL
        from core.marketing.shorts_generator import (
            _humanize_voiceover_text,
            apply_viral_format_to_script,
            get_script_for_pair_and_style,
        )

        bot_topics = [t for t in CURRICULUM_TOPICS if t["playlist"] == PLAYLIST_BOT_JOURNAL]
        for topic in bot_topics[:3]:
            base = get_script_for_pair_and_style(topic["pair"], style=topic["methodology"], direction="LONG")
            for fmt in ("challenge_diary", "instagram_5k_journal"):
                res = apply_viral_format_to_script(
                    base, topic["pair"], style=topic["methodology"], format_mode=fmt, strategy_topic=topic
                )
                spoken = _humanize_voiceover_text(res["voiceover"])
                self.assertEqual(spoken.lower().count("five thousand dollar"), 1, f"Repeated $5K phrase: {spoken}")
                self.assertNotIn("...", spoken)
                self.assertNotIn("(", spoken)
                self.assertNotIn(")", spoken)
                self.assertNotIn(":", spoken)
                self.assertLessEqual(len(spoken.split()), 85)

        sample = _humanize_voiceover_text("1H CCRS + 15M entry, 2.0x ATR stop, 0.50% risk on USDJPY.")
        self.assertIn("one hour", sample)
        self.assertIn("fifteen minute", sample)
        self.assertIn("two A T R", sample)
        self.assertIn("half a percent", sample)
        self.assertIn("Dollar Yen", sample)

        natural = _humanize_voiceover_text("Do not BUY early. Here is why it is cleaner at 10:00.")
        self.assertIn("Don't buy early.", natural)
        self.assertIn("Here's why it's cleaner at 10 o'clock.", natural)
        self.assertNotIn(":", natural)

    def test_journal_zero_bot_or_tech_jargon_and_includes_live_balance(self):
        """$5K Trading Journal narration, points, and captions must have ZERO bot/Python/quant/automated words and report live balance."""
        from core.marketing.content_curriculum import CURRICULUM_TOPICS, PLAYLIST_BOT_JOURNAL
        from core.marketing.shorts_generator import (
            _humanize_voiceover_text,
            apply_viral_format_to_script,
            get_script_for_pair_and_style,
        )

        bot_topics = [t for t in CURRICULUM_TOPICS if t["playlist"] == PLAYLIST_BOT_JOURNAL]
        forbidden_words = ("python", "quant", "bot", "automated", "engine", "algorithm", "ccrs", "system")

        for topic in bot_topics:
            for field_text in (topic["title"], topic["core"], topic["hook"], topic["badge"], str(topic["steps"])):
                for word in forbidden_words:
                    self.assertNotIn(word, field_text.lower(), f"Forbidden '{word}' in journal topic: {field_text}")

        sample_trade = {"pair": "EURUSD", "direction": "LONG", "realized_r": 1.50, "outcome": "WIN"}
        base = get_script_for_pair_and_style("EURUSD", style="smc", direction="LONG")
        res = apply_viral_format_to_script(
            base, "EURUSD", style="smc", format_mode="instagram_5k_journal", strategy_topic=bot_topics[0], trade=sample_trade
        )
        spoken = _humanize_voiceover_text(res["voiceover"])
        all_journal_text = " ".join([
            res["title"],
            res["hook_banner"],
            res["cta_banner"],
            res["voiceover"],
            spoken,
            " ".join(" ".join(map(str, p[:3])) for p in res["points"]),
        ]).lower()
        for word in forbidden_words:
            self.assertNotIn(word, all_journal_text, f"Forbidden technical word '{word}' leaked into journal: {all_journal_text}")

        self.assertIn("journal_stats", res)
        self.assertIn("episode", res["journal_stats"])
        self.assertIn("current_balance", res["journal_stats"])
        self.assertTrue(any("BALANCE" in p[0] for p in res["points"]))
        self.assertIn("balance", spoken.lower())

    def test_find_winning_setup_exact_150r_ratio_and_freak_gap_rejection(self):
        """Winning setups must enforce exact 1:1.50 reward-to-risk ratio and reject freak price-gap jumps."""
        from core.marketing.shorts_generator import _find_winning_setup_in_df

        dates = pd.date_range("2026-12-01", periods=70, freq="15min", tz="UTC")
        closes = np.linspace(1.0800, 1.0820, 70)
        opens = np.roll(closes, 1)
        opens[0] = closes[0]
        highs = np.maximum(opens, closes) + 0.0004
        lows = np.minimum(opens, closes) - 0.0004
        # Engineer clean sweep at bar 45 and smooth bullish run through 55
        lows[45] = 1.0788
        closes[45] = 1.0796
        opens[49] = 1.0802
        closes[49] = 1.0809
        for i in range(50, 58):
            opens[i] = closes[i - 1]
            closes[i] = opens[i] + 0.0005
            highs[i] = closes[i] + 0.0002
            lows[i] = opens[i] - 0.0001
        df_clean = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes}, index=dates)

        winner = _find_winning_setup_in_df(df_clean, "EURUSD", preferred_direction="LONG")
        self.assertIsNotNone(winner)
        rr = abs(winner["tp_price"] - winner["entry_price"]) / abs(winner["entry_price"] - winner["sl_price"])
        self.assertAlmostEqual(rr, 1.50, places=2)
        b_df = winner["bars"]
        post_entry_high = float(b_df["high"].iloc[winner["entry_idx"] + 1:].max())
        self.assertGreaterEqual(post_entry_high, winner["tp_price"] - 1e-9)

        # Now inject a freak 80-pip weekend open gap on bar 68 and flat prior bars so only the gap hits TP
        flat_dates = pd.date_range("2026-12-01", periods=70, freq="15min", tz="UTC")
        f_close = np.full(70, 1.0800)
        f_open = np.full(70, 1.0800)
        f_high = np.full(70, 1.0803)
        f_low = np.full(70, 1.0797)
        f_low[55] = 1.0785
        f_open[68] = 1.0880
        f_high[68] = 1.0890
        f_low[68] = 1.0875
        f_close[68] = 1.0885
        df_gap = pd.DataFrame({"open": f_open, "high": f_high, "low": f_low, "close": f_close}, index=flat_dates)
        self.assertIsNone(_find_winning_setup_in_df(df_gap, "EURUSD", preferred_direction="LONG"))

    def test_progressive_charts_reveal_gradually_and_clear_early_annotations(self):
        import numpy as np
        import pandas as pd
        from core.marketing.shorts_generator import render_progressive_candle_charts

        # Construct a clean 45-bar synthetic LONG setup:
        # range bars 0..21 around 1.1000..1.1030, sweep down at bar 23, reclaim + entry at bar 28, rallies to TP by bar 40
        n = 45
        idx = pd.date_range("2026-01-05 00:00", periods=n, freq="1h", tz="UTC")
        opens, highs, lows, closes = [], [], [], []
        for i in range(n):
            if i < 22:
                o = 1.1012 + (0.0004 if i % 2 == 0 else -0.0003)
                c = 1.1010 + (0.0002 if i % 3 == 0 else -0.0002)
                h = max(o, c) + 0.0012
                l = 1.1000 + (0.0002 if i != 15 else 0.0000)
            elif i == 22:
                o, h, l, c = 1.1010, 1.1012, 1.0996, 1.0998
            elif i == 23:
                # Liquidity sweep below 1.1000, closing back near range
                o, h, l, c = 1.0998, 1.1009, 1.0972, 1.1006
            elif 24 <= i <= 26:
                o = 1.1006 + (i - 24) * 0.0006
                c = o + 0.0006
                h = c + 0.0005
                l = o - 0.0003
            elif i == 27:
                # Pullback toward FVG/OB
                o, h, l, c = 1.1024, 1.1025, 1.1008, 1.1011
            elif i == 28:
                # Bullish confirmation / entry trigger
                o, h, l, c = 1.1011, 1.1028, 1.1009, 1.1025
            else:
                # Steady push up to 1.50R TP
                step = (i - 28) * 0.0006
                o = 1.1025 + step
                c = o + 0.0005
                h = c + 0.0004
                l = o - 0.0002
            opens.append(o)
            highs.append(h)
            lows.append(l)
            closes.append(c)

        df = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes}, index=idx)
        charts, (start_bar, sweep_idx, entry_idx, end_bar) = render_progressive_candle_charts(
            df, "EURUSD", direction="LONG", style="smc"
        )

        self.assertIn(start_bar, charts)
        self.assertIn(sweep_idx + 1, charts)
        self.assertIn(entry_idx + 1, charts)
        self.assertIn(end_bar, charts)
        self.assertEqual(sorted(charts.keys())[0], start_bar)
        self.assertEqual(sorted(charts.keys())[-1], end_bar)

        # Verify each milestone stage transitions visually (gradual appear/fade across stages)
        milestones = [charts[start_bar], charts[sweep_idx + 1], charts[entry_idx + 1], charts[end_bar]]
        arrays = [np.asarray(img.convert("RGB"), dtype=np.int16) for img in milestones]
        for prev_arr, next_arr in zip(arrays, arrays[1:]):
            diff_pixels = np.count_nonzero(np.abs(next_arr - prev_arr).sum(axis=2) > 15)
            self.assertGreater(diff_pixels, 500)

    def test_youtube_retention_fixes_pain_point_hooks_slashes_and_focus_visuals(self):
        import pandas as pd
        from core.marketing.content_curriculum import CURRICULUM_BY_KEY
        from core.marketing.shorts_generator import (
            _humanize_voiceover_text,
            _infer_visual_focus,
            apply_viral_format_to_script,
            get_script_for_pair_and_style,
            render_progressive_candle_charts,
        )

        # 1. Verify Asian High/Low slash expands cleanly without stumble & never repeats pair twice
        asian_topic = CURRICULUM_BY_KEY["strat_asian_sweep_reversal_eurusd"]
        base_ict = get_script_for_pair_and_style("EURUSD", style="ict", direction="LONG")
        asian_adapted = apply_viral_format_to_script(base_ict, "EURUSD", style="ict", strategy_topic=asian_topic)
        asian_spoken = _humanize_voiceover_text(asian_adapted["voiceover"])
        self.assertNotIn("/", asian_spoken)
        self.assertEqual(asian_spoken.lower().count("euro dollar"), 1)
        self.assertNotIn("asian high and low sweep strategy", asian_spoken.lower())

        # 2. Verify FVG trap, swing highs/lows, and OB filter open with pain-point hooks & map matching visuals at 00:00
        fvg_topic = CURRICULUM_BY_KEY["trap_trap_unconfirmed_fvg_xauusd"]
        swing_topic = CURRICULUM_BY_KEY["ict_course_02_swing_highs_lows"]
        ob_topic = CURRICULUM_BY_KEY["howto_01_find_valid_ob"]

        self.assertEqual(_infer_visual_focus(fvg_topic), "fvg")
        self.assertEqual(_infer_visual_focus(swing_topic), "swing")
        self.assertEqual(_infer_visual_focus(ob_topic), "ob")
        self.assertEqual(_infer_visual_focus(asian_topic), "asian_pdh")

        fvg_script = apply_viral_format_to_script(
            get_script_for_pair_and_style("XAUUSD", style="ict"), "XAUUSD", style="ict", strategy_topic=fvg_topic
        )
        swing_script = apply_viral_format_to_script(
            get_script_for_pair_and_style("XAUUSD", style="pa"), "XAUUSD", style="pa", strategy_topic=swing_topic
        )
        self.assertTrue(fvg_script["voiceover"].startswith(("Stop ", "Never ", "Don't ")))
        self.assertLessEqual(len(fvg_script["voiceover"].split()), 65)
        self.assertTrue(swing_script["voiceover"].startswith(("Stop ", "Never ", "Don't ")))

        # 3. Verify topic-matched focus_visual renders cleanly at 00:00 (start_bar)
        n = 45
        idx = pd.date_range("2026-01-05 00:00", periods=n, freq="1h", tz="UTC")
        opens, highs, lows, closes = [], [], [], []
        for i in range(n):
            if i < 22:
                o, h, l, c = 1.1012, 1.1024, 1.1000, 1.1010
            elif i == 22:
                o, h, l, c = 1.1010, 1.1012, 1.0996, 1.0998
            elif i == 23:
                o, h, l, c = 1.0998, 1.1009, 1.0972, 1.1006
            elif i <= 27:
                o = 1.1006 + (i - 24) * 0.0005
                c = o + 0.0005
                h, l = c + 0.0004, o - 0.0003
            else:
                o = 1.1011 + (i - 28) * 0.0006
                c = o + 0.0005
                h, l = c + 0.0004, o - 0.0002
            opens.append(o); highs.append(h); lows.append(l); closes.append(c)

        df = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes}, index=idx)
        fvg_charts, idxs = render_progressive_candle_charts(df, "XAUUSD", direction="LONG", style="ict", focus_visual="fvg")
        self.assertIn(idxs[0], fvg_charts)


if __name__ == "__main__":
    unittest.main()
