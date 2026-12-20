"""
Structured 200+ Topic Curriculum & Playlist Architecture
=======================================================
Eliminates random/repetitive posting by organizing 212 distinct, aligned topics
into 6 clear YouTube Playlists & Series:
  1. ICT Complete Course (Beginner to Pro) — 36 sequential episodes (Ep. 01 -> Ep. 36)
  2. High-Probability Trading Strategies   — 48 rule-based setups (ICT/SMC/PA/Indicators)
  3. How-To Trading Mastery                — 36 practical step-by-step execution guides
  4. Why 90% Lose This Setup               — 32 retail trap & psychology breakdowns
  5. Guess Buy or Sell? (Chart Quiz)       — 36 interactive chart quizzes
  6. QuantFlow $5K Bot & Live Journal      — 24 live execution & prop-risk breakdowns

Every topic carries aligned metadata for:
  - playlist (YouTube Playlist target)
  - badge (top-left header series badge)
  - hook (0-2.2s hook pill)
  - title (header & YouTube title)
  - methodology ('ict' | 'smc' | 'pa')
  - chart_mode ('ict' | 'smc' | 'pa' | 'ind_ema' | 'ind_bb' | 'quiz')
  - pair ('EURUSD' | 'USDCAD' | 'USDCHF' | 'AUDUSD' | 'XAUUSD')
  - voiceover_core (2-sentence core explanation)
  - steps (5 aligned lower-third stage labels matching video Phases 1-5)
"""

from typing import Any, Dict, List, Optional

PLAYLIST_ICT_COURSE = "ICT Complete Course (Beginner to Pro)"
PLAYLIST_STRATEGIES = "High-Probability Trading Strategies"
PLAYLIST_HOW_TO = "How-To Trading Mastery"
PLAYLIST_TRAPS = "Why 90% Lose This Setup"
PLAYLIST_QUIZ = "Guess Buy or Sell? (Chart Quiz)"
PLAYLIST_BOT_JOURNAL = "QuantFlow $5K Bot & Live Journal"

ALL_PLAYLISTS = (
    PLAYLIST_ICT_COURSE,
    PLAYLIST_STRATEGIES,
    PLAYLIST_HOW_TO,
    PLAYLIST_TRAPS,
    PLAYLIST_QUIZ,
    PLAYLIST_BOT_JOURNAL,
)

# ---------------------------------------------------------------------------
# 1. ICT COMPLETE COURSE (36 Sequential Episodes: Ep. 01 -> Ep. 36)
# ---------------------------------------------------------------------------
_ICT_LESSONS = [
    ("market_structure_basics", "Market Structure Basics (HH/HL vs LH/LL)", "EURUSD", "ict", "ict",
     "Bullish structure prints higher highs and higher lows, while bearish structure prints lower lows and lower highs. Always trade with the active 1H swing leg rather than guessing tops."),
    ("swing_highs_lows", "How to Mark Valid Swing Highs & Lows", "XAUUSD", "pa", "pa",
     "A true swing high needs a higher middle candle flanked by lower highs on both sides. Marking only valid swings prevents fake break signals."),
    ("bos_vs_choch", "Break of Structure (BOS) vs Change of Character", "USDJPY", "smc", "smc",
     "A Break of Structure confirms trend continuation, whereas a Change of Character warns of an early shift. Never confuse an internal pullback with a real trend reversal."),
    ("market_structure_shift", "Market Structure Shift (MSS) After Liquidity", "EURUSD", "ict", "ict",
     "A valid Market Structure Shift happens only after price sweeps an obvious liquidity pool and closes impulsively through the prior swing."),
    ("buy_side_liquidity", "Buy-Side Liquidity (BSL) Explained", "XAUUSD", "ict", "ict",
     "Buy-Side Liquidity sits as resting buy stops above old highs and double tops. Smart Money pushes price up to trigger those stops before reversing."),
    ("sell_side_liquidity", "Sell-Side Liquidity (SSL) Explained", "USDJPY", "ict", "ict",
     "Sell-Side Liquidity pools beneath obvious lows and support floors. Wait for the stop sweep below support instead of placing your stop right with retail."),
    ("equal_highs_lows", "Equal Highs & Equal Lows (EQH / EQL)", "EURUSD", "ict", "ict",
     "Clean double tops and double bottoms act like magnets because retail traders stack stops just beyond them. Institutions target those pools first."),
    ("pdh_pdl_levels", "Previous Day High & Low (PDH / PDL)", "XAUUSD", "ict", "ict",
     "Previous Day High and Low are the highest-probability intraday magnets. Watch for a sweep of yesterday's extreme followed by a 15M shift."),
    ("pwh_pwl_levels", "Previous Week High & Low (PWH / PWL)", "XAUUSD", "ict", "ict",
     "Weekly highs and lows frame the institutional narrative for the entire week. Reaction at PWH or PWL often sets the biggest multi-day swings."),
    ("asian_session_range", "Asian Session Range (00:00-06:00 UTC)", "EURUSD", "ict", "ict",
     "The Asian session builds tight liquidity above its high and below its low. London often sweeps one side as a trap before delivering the real move."),
    ("london_judas_swing", "London Open Killzone & Judas Swing", "EURUSD", "ict", "ict",
     "At London Open, the first sharp move is frequently a false Judas Swing designed to raid Asian stops. Wait for displacement back inside the range."),
    ("ny_killzone_open", "New York Open Killzone (08:30-11:00 EST)", "GBPUSD", "ict", "ict",
     "New York Open injects peak USD volume and either continues London's trend or reverses London's high-of-day sweep."),
    ("london_close_reversal", "London Close Reversal Window", "EURUSD", "ict", "ict",
     "Between 10:00 and 12:00 New York time, institutional profit-taking often creates clean counter-trend retracements into higher-timeframe levels."),
    ("silver_bullet_10am", "10AM NY Silver Bullet Setup", "EURUSD", "ict", "ict",
     "During the 10 to 11 AM New York Silver Bullet hour, look for a liquidity sweep followed by a crisp 3-candle Fair Value Gap entry."),
    ("fair_value_gap", "Fair Value Gap (FVG) True Displacement", "XAUUSD", "ict", "ict",
     "A Fair Value Gap is a 3-candle imbalance where candle one and three wicks do not overlap. It proves aggressive institutional buying or selling."),
    ("inverse_fvg", "Inverse Fair Value Gap (IFVG) Reversal", "GBPUSD", "ict", "ict",
     "When price slices cleanly through an opposing Fair Value Gap and closes beyond it, that failed gap flips into an Inverse FVG entry zone."),
    ("consequent_encroachment", "Consequent Encroachment (50% of FVG / Wick)", "EURUSD", "ict", "ict",
     "The exact 50 percent midpoint of a large Fair Value Gap or rejection wick acts as surgical precision support or resistance."),
    ("order_block_basics", "Bullish & Bearish Order Blocks (+OB / -OB)", "XAUUSD", "smc", "smc",
     "An Order Block is the last opposing candle right before an explosive Break of Structure. Institutions return to mitigate remaining orders there."),
    ("breaker_block_course", "High-Probability Breaker Blocks", "XAUUSD", "smc", "smc",
     "When a liquidity sweep breaks an old Order Block and flips structure, that failed Order Block becomes a powerful Breaker Block on retest."),
    ("mitigation_vs_breaker", "Mitigation Block vs Breaker Block", "USDCAD", "smc", "smc",
     "A Breaker Block forms after a stop sweep, while a Mitigation Block forms when price fails to make a new extreme before reversing."),
    ("rejection_block", "Rejection Blocks (Long Wick Entries)", "EURUSD", "pa", "pa",
     "A Rejection Block focuses on the body-to-wick zone of an extreme candle where aggressive absorption stopped price cold."),
    ("propulsion_block", "Propulsion Blocks in Strong Trends", "XAUUSD", "smc", "smc",
     "When price taps an existing Order Block and launches an even faster continuation candle, that secondary candle becomes a Propulsion Block."),
    ("premium_vs_discount", "Premium vs Discount Dealing Ranges", "XAUUSD", "ict", "ict",
     "Split any swing leg at 50 percent equilibrium. Never buy in expensive Premium above 50 percent, and never sell in cheap Discount below 50 percent."),
    ("ote_fibonacci", "Optimal Trade Entry (0.618-0.786 OTE)", "EURUSD", "ict", "ict",
     "The 61.8 to 78.6 percent retracement inside Discount or Premium offers tight stops and asymmetric 1.50R to 2.00R payoffs."),
    ("smt_divergence_course", "SMT Divergence (EUR/USD vs GBP/USD)", "EURUSD", "ict", "ict",
     "When EUR USD sweeps a new low while GBP USD holds a higher low, Smart Money Divergence exposes hidden institutional accumulation."),
    ("dxy_correlation", "DXY Correlation & Dollar Index Bias", "EURUSD", "ict", "ict",
     "Always check the Dollar Index before executing USD pairs. If DXY sweeps resistance into a bearish FVG, look for longs on EUR USD."),
    ("power_of_three", "Power of 3: Accumulation, Manipulation, Distribution", "XAUUSD", "ict", "ict",
     "Every clean session candle opens, accumulates orders, manipulates retail with a false wick, and then distributes in the true direction."),
    ("daily_ohlc_anatomy", "Daily Candle OHLC Anatomy (AMD)", "GBPUSD", "ict", "ict",
     "In a bullish daily candle, the opening price drops down first to form the low wick (manipulation) before expanding up to close near the high."),
    ("midnight_ny_open", "Midnight New York Open Price Filter", "EURUSD", "ict", "ict",
     "Midnight New York open price separates cheap longs below the open from expensive shorts above the open for clean intraday timing."),
    ("inducement_mechanics", "Inducement Before Real Expansion", "EURUSD", "smc", "smc",
     "Institutions engineer an obvious internal swing before the real Order Block to bait early entries and sweep their stops first."),
    ("liquidity_void_vs_fvg", "Liquidity Void vs Fair Value Gap", "XAUUSD", "ict", "ict",
     "A Liquidity Void spans multiple wide candles of thin trading, whereas a Fair Value Gap is a single 3-candle imbalance inside that displacement."),
    ("balanced_price_range", "Balanced Price Range (BPR)", "XAUUSD", "ict", "ict",
     "When a sharp drop through a Fair Value Gap is immediately followed by an opposing surge leaving a second FVG, the overlapping zone is a Balanced Price Range."),
    ("htf_narrative", "Higher Timeframe Narrative (4H/1H Bias)", "EURUSD", "ict", "ict",
     "Lower timeframes only execute what higher timeframes dictate. Start on the 1H chart to find the Draw on Liquidity before dropping to 15M."),
    ("top_down_execution", "Top-Down Alignment (1H Bias + 15M Entry)", "GBPUSD", "ict", "ict",
     "Align 1H macro direction with a 15M liquidity sweep and FVG retest. Two timeframes in harmony drastically cut false signals."),
    ("draw_on_liquidity", "Draw on Liquidity (Targeting Opposing Pools)", "XAUUSD", "ict", "ict",
     "Before clicking buy or sell, ask where price is drawn next. Your Take Profit belongs just ahead of an opposing clean liquidity pool."),
    ("ict_master_checklist", "Complete ICT A+ Execution Checklist", "EURUSD", "ict", "ict",
     "HTF Draw on Liquidity, session killzone timing, clean sweep, MSS with displacement, Discount or Premium FVG entry, and fixed 1.50R target."),
]


# ---------------------------------------------------------------------------
# 2. HIGH-PROBABILITY TRADING STRATEGIES (48 Rule-Based Setups)
# ---------------------------------------------------------------------------
_STRATEGY_SPECS = [
    ("ob_sweep_filter", "High-Win-Rate Filter: Order Block + Sweep", "smc", "smc",
     "Never buy a random Order Block. Wait for a sweep of prior lows first, then a BOS, then enter on the OB mitigation."),
    ("fvg_killzone", "London Killzone + FVG Continuation", "ict", "ict",
     "Combine London Open momentum with a 15M Fair Value Gap retest in 1H trend direction for clean 1.50R follow-through."),
    ("asian_sweep_reversal", "Asian High/Low Sweep Strategy", "ict", "ict",
     "Mark the 00 to 06 UTC Asian range. When London sweeps one side and closes back inside, target the opposite end of the range."),
    ("silver_bullet_setup", "10AM Silver Bullet + OTE Confluence", "ict", "ict",
     "During the 10AM New York hour, pair a sweep with a 61.8 percent OTE retracement inside a Fair Value Gap."),
    ("breaker_fvg_combo", "Breaker Block + FVG Confluence Setup", "smc", "smc",
     "When a Breaker Block overlaps directly with a fresh Fair Value Gap, institutional defense is twice as strong."),
    ("smt_mss_setup", "SMT Divergence + MSS Reversal Strategy", "ict", "ict",
     "Spot divergence between correlated pairs at a key level, then execute on the very first 15M Market Structure Shift."),
    ("pdh_pdl_raid", "Previous Day High/Low Liquidity Raid", "ict", "ict",
     "Wait for price to spike above PDH or below PDL, reject with a strong wick, and ride the mean reversion to 1.50R."),
    ("ema200_20_pullback", "200-EMA Trend + 20-EMA Pullback Strategy", "pa", "ind_ema",
     "Trade strictly in the direction of the 200 EMA and enter on 20 EMA dynamic pullbacks with a confirmed rejection close."),
    ("ema_crossover_retest", "20/50 EMA Trend Pullback + Structure", "pa", "ind_ema",
     "Wait for the 20 EMA to cross the 50 EMA with displacement, then enter only on the first structured pullback."),
    ("rsi_div_liquidity", "RSI Divergence + Liquidity Sweep Setup", "pa", "smc",
     "Pair bullish or bearish RSI divergence strictly with a stop-hunt wick below support or above resistance."),
    ("bb_squeeze_break", "Bollinger Band Squeeze + Expansion Strategy", "pa", "ind_bb",
     "When Bollinger Bands tighten into a low-volatility coil, trade the first full-body close outside the band on retest."),
    ("engulfing_sr_flip", "Engulfing Candle at S/R Flip Strategy", "pa", "pa",
     "Wait for broken resistance to turn into support, then enter on a decisive bullish engulfing close."),
    ("pin_bar_daily_level", "Pin Bar Rejection at Key Daily Level", "pa", "pa",
     "A long-wick Pin Bar rejecting a higher-timeframe level offers natural stop protection behind the wick extreme."),
    ("inside_bar_coil", "Inside Bar Volatility Breakout Setup", "pa", "pa",
     "After a tight inside bar forms at key structure, trade the break and continuation in the 1H trend direction."),
    ("double_bottom_sweep", "False Double Bottom Liquidity Setup", "smc", "smc",
     "Instead of buying the first double bottom, wait for price to undercut it slightly, sweep stops, and reclaim structure."),
    ("trendline_raid_setup", "Trendline Liquidity Sweep Strategy", "smc", "smc",
     "Retail trendlines build concentrated stop pools. Enter after the trendline breaks, sweeps stops, and shifts back."),
]
_STRATEGY_PAIRS = ["XAUUSD", "EURUSD", "GBPUSD"]


# ---------------------------------------------------------------------------
# 3. HOW-TO TRADING MASTERY (36 Step-by-Step Guides)
# ---------------------------------------------------------------------------
_HOW_TO_SPECS = [
    ("find_valid_ob", "How to Find a Valid Order Block (3-Rule Filter)", "smc", "smc", "EURUSD",
     "A valid Order Block must sweep liquidity, create a Fair Value Gap displacement, and break market structure cleanly."),
    ("spot_fake_breakout", "How to Spot Fake vs Real Breakouts", "pa", "pa", "XAUUSD",
     "Fake breakouts spike on thin wicks and close back inside the range. Real breakouts close with full candle bodies and hold on retest."),
    ("draw_key_sr", "How to Draw Institutional Support & Resistance", "pa", "pa", "XAUUSD",
     "Mark clean swing highs and lows where major displacement started, not every minor 5-minute wiggle."),
    ("mark_asian_range", "How to Mark Asian High & Low Correctly", "ict", "ict", "EURUSD",
     "Box the exact 00:00 to 06:00 UTC highs and lows. Those two horizontal lines are London's primary liquidity targets."),
    ("identify_displacement", "How to Identify True Institutional Displacement", "ict", "ict", "XAUUSD",
     "True displacement prints large-bodied candles with minimal wicks and leaves an unmistakable Fair Value Gap behind."),
    ("place_stop_loss", "How to Place Stop Loss Without Getting Wicked", "pa", "pa", "EURUSD",
     "Always keep stops above 15 pips or 2.0 ATR beyond structural invalidation so normal broker spread noise cannot clip you."),
    ("spot_liquidity_pools", "How to Spot Equal Highs & Liquidity Pools", "ict", "ict", "GBPUSD",
     "Look for two or more swing highs or lows lined up closely on the 15M or 1H chart. Stops are clustered right behind them."),
    ("use_premium_discount", "How to Use Premium & Discount Zones", "ict", "ict", "XAUUSD",
     "Pull a Fibonacci from swing low to swing high. Only take buys below 50 percent Discount and sells above 50 percent Premium."),
    ("confirm_mss", "How to Confirm a Market Structure Shift", "ict", "ict", "GBPUSD",
     "Wait for an actual candle body close beyond the protected swing level rather than entering on a weak wick pierce."),
    ("trade_gold_safely", "How to Trade Gold (XAUUSD) Without Blowing Up", "smc", "smc", "XAUUSD",
     "Gold whipsaws tight stops. Cut lot size proportionally, keep stops 20 to 35 dollars wide, and wait for 1H USD confirmation."),
    ("avoid_chop_ranges", "How to Avoid Choppy Consolidation Traps", "pa", "ind_bb", "EURUSD",
     "When candles overlap inside flat Bollinger Bands mid-range, stay flat and wait for a session liquidity sweep first."),
    ("scale_prop_lots", "How to Size Lots for a $5,000 Prop Account", "pa", "pa", "XAUUSD",
     "Fix risk at 0.50 percent or 25 dollars per trade and divide by stop distance so a 20-pip stop or 30-pip stop risks the exact same cash."),
    ("read_rejection_wicks", "How to Read Candlestick Wicks Like Smart Money", "pa", "pa", "XAUUSD",
     "A long wick piercing a key level means aggressive limit orders absorbed market breakout traders at that price."),
    ("filter_bad_fvgs", "How to Filter Low-Quality Fair Value Gaps", "ict", "ict", "EURUSD",
     "Ignore tiny FVGs inside choppy ranges. Only trade FVGs created right after a liquidity sweep and structure break."),
    ("combine_1h_15m", "How to Combine 1H Bias with 15M Entries", "ict", "ict", "GBPUSD",
     "Determine directional bias on the 1H chart, then drop to 15M strictly to time the pullback or sweep entry."),
    ("trail_sl_safely", "How to Trail Stop Loss at +1.20R Safely", "pa", "pa", "EURUSD",
     "Never move stops to breakeven too early. Halve risk at +1.20R and lock profit only once +1.50R expansion confirms."),
    ("spot_inducement", "How to Spot Inducement Before Entering", "smc", "smc", "XAUUSD",
     "If a clean internal swing sits right in front of your Order Block, wait for price to sweep that decoy first."),
    ("use_smt_eurusd", "How to Use SMT Divergence on EURUSD", "ict", "ict", "EURUSD",
     "Compare EUR USD and GBP USD highs or lows side by side at session opens; a non-confirmation warns of reversal."),
    ("master_ote_entries", "How to Master 0.618-0.786 OTE Entries", "ict", "ict", "XAUUSD",
     "Anchor Fibonacci from the sweep extreme to the displacement high; enter inside the 61.8 to 78.6 percent pocket."),
    ("trade_ny_overlap", "How to Trade the London-NY Session Overlap", "ict", "ict", "EURUSD",
     "12:00 to 16:00 UTC delivers peak FX liquidity and tightest spreads, making breakouts and pullbacks far cleaner."),
    ("use_200_ema_filter", "How to Use the 200 EMA as a Macro Trend Filter", "pa", "ind_ema", "GBPUSD",
     "Stay strictly on the buy side when price holds above a rising 200 EMA, and focus on shorts below a falling 200 EMA."),
    ("trade_sr_flips", "How to Trade Clean Support-Resistance Flips", "pa", "pa", "EURUSD",
     "Old resistance becomes new support only after a strong close above and a controlled low-volume retest."),
    ("execute_15r_targets", "How to Target 1:1.50R Consistently", "pa", "pa", "XAUUSD",
     "At 1 to 1.50 risk-reward, winning just 45 percent of trades produces steady positive expectancy without needing home runs."),
    ("spot_breaker_blocks", "How to Spot High-Conviction Breaker Blocks", "smc", "smc", "EURUSD",
     "Find an Order Block that failed after a liquidity sweep; wait for price to return to that exact flipped zone."),
    ("read_bb_squeeze", "How to Trade Bollinger Band Squeezes Cleanly", "pa", "ind_bb", "XAUUSD",
     "Narrow bands signal stored energy. Wait for the first expansion close outside the band and ride the continuation."),
    ("handle_news_spikes", "How to Handle High-Impact News Volatility", "ict", "ict", "XAUUSD",
     "Never gamble before CPI or NFP releases; let the initial spike sweep both sides, then trade the structured aftermath."),
    ("build_pre_market_plan", "How to Build a 5-Minute Pre-London Chart Plan", "ict", "ict", "EURUSD",
     "Mark PDH, PDL, Asian High/Low, and 1H bias before London opens so you never chase candles emotionally."),
    ("prevent_overtrading", "How to Stop Overtrading on Lower Timeframes", "pa", "pa", "XAUUSD",
     "Limit execution to 15M sweeps aligned with 1H flow and cap daily trades so choppy sessions never drain profits."),
    ("identify_ifvg", "How to Spot Inverse Fair Value Gaps (IFVG)", "ict", "ict", "GBPUSD",
     "When sellers fail to hold a bearish FVG and buyers close decisively above it, buy the retest of that flipped gap."),
    ("trade_inside_bars", "How to Trade Inside Bar Continuation Setups", "pa", "pa", "XAUUSD",
     "Look for an inside bar forming right at a 20-EMA pullback; enter on the trend-aligned breakout candle."),
    ("spot_pin_bar_traps", "How to Tell a Real Pin Bar from Random Noise", "pa", "pa", "EURUSD",
     "A true Pin Bar forms at a major swing extreme or liquidity sweep, never randomly in the middle of consolidation."),
    ("combine_rsi_sweep", "How to Pair RSI Divergence with Liquidity Sweeps", "pa", "smc", "USDCAD",
     "Wait for price to make a marginal new low while RSI prints a higher low right as support stops are swept."),
    ("pick_best_fx_pairs", "How to Pick the Cleanest Forex Pairs to Trade", "pa", "pa", "EURUSD",
     "Focus on liquid majors like EUR USD, USD CAD, USD CHF, and AUD USD rather than erratic illiquid crosses."),
    ("manage_drawdown", "How to Protect Prop Firm Daily Drawdown", "pa", "pa", "EURUSD",
     "Keep per-trade risk at 0.50 percent so even four consecutive losses stay comfortably inside a 5 percent daily limit."),
    ("validate_retest", "How to Confirm a Retest Before Clicking Buy", "pa", "pa", "XAUUSD",
     "Wait for the retest candle to reject the zone and close in your direction before committing capital."),
    ("align_weekly_daily", "How to Align Weekly Bias with Daily Setups", "ict", "ict", "XAUUSD",
     "Check whether the weekly candle is expanding toward PWH or PWL before hunting 15M entries."),
]


# ---------------------------------------------------------------------------
# 4. WHY 90% LOSE THIS SETUP (32 Retail Trap & Psychology Breakdowns)
# ---------------------------------------------------------------------------
_TRAP_SPECS = [
    ("trap_random_ob", "Why 90% Lose Order Block Trades (No Sweep)", "smc", "smc", "EURUSD",
     "Most traders mark every candle as an Order Block and get stopped out because they buy before liquidity is swept."),
    ("trap_retail_breakout", "Why 90% Lose Breakout Trades Above Highs", "smc", "smc", "XAUUSD",
     "Buying the first candle above resistance puts your entry right where institutions offload into retail buy stops."),
    ("trap_double_top", "Why Double Tops Fail on EURUSD", "ict", "ict", "EURUSD",
     "Textbook double tops leave obvious buy stops just above equal highs, making them prime targets for a stop hunt."),
    ("trap_chasing_gold", "Why Chasing Gold Candles Blows Accounts", "smc", "smc", "XAUUSD",
     "Entering after a giant Gold impulse candle leaves a huge stop distance right before price snaps back to fill the FVG."),
    ("trap_5pip_stop", "Why Tight 5-Pip Stop Losses Always Lose", "pa", "pa", "EURUSD",
     "A 5-pip stop sits inside normal 15M spread and volatility noise. Institutional stops belong beyond 15+ pips or 2.0 ATR."),
    ("trap_trendline_early", "Why Early Trendline Touches Get Wicked", "smc", "smc", "GBPUSD",
     "Retail trendlines attract clustered stops underneath; price dips through the line to grab liquidity before moving."),
    ("trap_mid_range", "Why Trading Mid-Range Kills Win Rate", "ict", "ict", "XAUUSD",
     "Entering at 50 percent equilibrium gives terrible risk-to-reward and gets chopped up by both buyers and sellers."),
    ("trap_asian_chop", "Why Trading Asian Chop Drains Prop Accounts", "ict", "ict", "EURUSD",
     "Low Asian liquidity creates fake micro-breaks. Wait for London or New York volume to sweep a boundary first."),
    ("trap_rsi_oversold", "Why Buying Oversold RSI Alone Fails", "pa", "ind_ema", "EURUSD",
     "In a strong institutional downtrend, RSI can stay oversold for hours while smart money keeps selling pullbacks."),
    ("trap_unconfirmed_fvg", "Why Unconfirmed FVGs Get Blown Through", "ict", "ict", "XAUUSD",
     "Touching a Fair Value Gap without higher-timeframe alignment or a 15M reaction candle turns you into exit liquidity."),
    ("trap_moving_sl", "Why Moving Your Stop Loss Further Back Fails", "pa", "pa", "XAUUSD",
     "Widening stops after entry turns a controlled 1R loss into a 3R account-wrecking hit."),
    ("trap_breakeven_early", "Why Moving to Breakeven Too Fast Hurts Expectancy", "pa", "pa", "EURUSD",
     "Dragging your stop to entry at +0.3R guarantees normal pullback wicks kick you out right before TP hits."),
    ("trap_fighting_1h", "Why Fighting the 1H Trend Costs You Wins", "ict", "ict", "GBPUSD",
     "Counter-trend 5M scalps against strong 1H flow get run over when higher-timeframe players reload."),
    ("trap_news_gamble", "Why Guessing News Candles Is Financial Suicide", "pa", "pa", "XAUUSD",
     "Spread widening during CPI or FOMC slips both stops and entries before direction even settles."),
    ("trap_revenge_trade", "Why Revenge Trading After 1 Loss Ruins Weeks", "pa", "pa", "XAUUSD",
     "Doubling lot size to win back one stop-out violates prop risk rules and turns a normal loss into drawdown breach."),
    ("trap_no_inducement", "Why Ignoring Inducement Gets You Swept", "smc", "smc", "EURUSD",
     "If you enter on the first internal pullback above your true Order Block, you become the liquidity fueling the tap."),
]


# ---------------------------------------------------------------------------
# 5. GUESS BUY OR SELL? (27 Interactive Chart Quizzes)
# ---------------------------------------------------------------------------
_QUIZ_SCENARIOS = [
    ("london_sweep_quiz", "London Sweep Trap", "ict", "ict"),
    ("ob_mitigation_quiz", "Order Block Tap", "smc", "smc"),
    ("fvg_retest_quiz", "Fair Value Gap Retest", "ict", "ict"),
    ("pin_bar_quiz", "Pin Bar at Key S/R", "pa", "pa"),
    ("smt_div_quiz", "SMT Divergence Signal", "ict", "ict"),
    ("sr_flip_quiz", "Break & Retest Flip", "pa", "pa"),
    ("breaker_quiz", "Breaker Block Retest", "smc", "smc"),
    ("ema_pullback_quiz", "200-EMA Trend Pullback", "pa", "ind_ema"),
    ("bb_squeeze_quiz", "Bollinger Squeeze Break", "pa", "ind_bb"),
]
_QUIZ_PAIRS = ["XAUUSD", "USDJPY", "EURUSD"]


# ---------------------------------------------------------------------------
# 6. $5,000 TRADING JOURNAL (24 Human Execution & Risk Journal Topics)
# ---------------------------------------------------------------------------
_BOT_JOURNAL_SPECS = [
    ("ccrs_1h_macro_flow", "1H Direction + 15M Sweep Entry", "ict", "ict",
     "First check the one hour trend direction, then drop to the fifteen minute chart for a clean sweep and pullback entry."),
    ("atr_stop_protection", "Wide Stop Placement Beyond Wicks", "pa", "pa",
     "Place your stop safely beyond swing invalidation so normal spread spikes never knock you out early."),
    ("vol_cushion_trailing", "Smart Profit Lock After +1.20R", "smc", "smc",
     "Trim risk once price expands into profit, then trail cleanly toward the one point five R target."),
    ("prop_risk_050", "Strict $25 Fixed Risk Discipline", "pa", "ind_ema",
     "Adjust lot size to your stop width so every single trade risks the exact same twenty-five dollars."),
    ("liquidity_sweep_bot", "Patient 15M Stop Sweep Reclaim", "ict", "ict",
     "Let impatient breakout buyers get trapped first, then enter only on the confirmed fifteen minute close."),
    ("order_block_bot_rule", "Clean Order Block Pullback Setup", "smc", "smc",
     "Skip messy mid-range candles and wait patiently for price to tap a fresh structure zone."),
]


def _make_steps(
    s1: tuple,
    s2: tuple,
    s3: tuple,
    s4: tuple,
    s5: tuple,
) -> List[tuple]:
    return [s1, s2, s3, s4, s5]


def _build_curriculum() -> List[Dict[str, Any]]:
    topics: List[Dict[str, Any]] = []

    # 1. ICT Complete Course (36 episodes)
    for ep_idx, (key, title, pair, meth, cmode, core) in enumerate(_ICT_LESSONS, start=1):
        ep_num = f"Ep. {ep_idx:02d}"
        topics.append({
            "topic_key": f"ict_course_{ep_idx:02d}_{key}",
            "playlist": PLAYLIST_ICT_COURSE,
            "episode_num": ep_idx,
            "badge": f"ICT COURSE · {ep_num.upper()}",
            "hook": f"ICT {ep_num.upper()}: {title.split('(')[0].strip().upper()[:30]}",
            "title": f"ICT Complete Course {ep_num}: {title}",
            "pair": pair,
            "methodology": meth,
            "chart_mode": cmode,
            "core": core,
            "steps": _make_steps(
                ("STEP 1 · LESSON", f"ICT {ep_num}", "Understand market context first", (0, 229, 255)),
                ("STEP 2 · LIQUIDITY", "Spot the Stop Pool", "Wait for the sweep / manipulation", (255, 179, 0)),
                ("STEP 3 · CONFIRM", "Structure & Imbalance", "Look for displacement close", (41, 98, 255)),
                ("STEP 4 · EXECUTE", "Protected Entry & SL", "Risk fixed 0.50% beyond swing", (0, 230, 118)),
                ("STEP 5 · TARGET", "1:1.50R Clean Exit", "Save & watch next episode", (255, 215, 0)),
            ),
        })

    # 2. High-Probability Trading Strategies (16 specs x 3 pairs = 48 topics)
    for idx, (skey, sname, meth, cmode, core) in enumerate(_STRATEGY_SPECS):
        for p_offset in range(3):
            pair = _STRATEGY_PAIRS[(idx + p_offset) % len(_STRATEGY_PAIRS)]
            disp_pair = "Gold" if pair == "XAUUSD" else pair
            topics.append({
                "topic_key": f"strat_{skey}_{pair.lower()}",
                "playlist": PLAYLIST_STRATEGIES,
                "episode_num": None,
                "badge": f"{meth.upper()} STRATEGY · {pair}",
                "hook": f"{sname.upper()[:34]}",
                "title": f"{sname} on {disp_pair}",
                "pair": pair,
                "methodology": meth,
                "chart_mode": cmode,
                "core": core,
                "steps": _make_steps(
                    ("1. SETUP CONTEXT", f"{disp_pair} Macro Bias", "Align 1H directional flow", (0, 229, 255)),
                    ("2. LIQUIDITY TRIGGER", "Wait for the Sweep", "Do not chase unconfirmed candles", (255, 179, 0)),
                    ("3. ENTRY SIGNAL", sname[:26], "Enter on confirmed candle close", (41, 98, 255)),
                    ("4. RISK CONTROL", "Protected Invalidation", "Stop loss beyond structural swing", (255, 82, 82)),
                    ("5. TARGETING", "Clean 1:1.50R Take Profit", "Systematic prop-safe payoff", (0, 230, 118)),
                ),
            })

    # 3. How-To Trading Mastery (36 topics)
    for idx, (hkey, htitle, meth, cmode, pair, core) in enumerate(_HOW_TO_SPECS, start=1):
        topics.append({
            "topic_key": f"howto_{idx:02d}_{hkey}",
            "playlist": PLAYLIST_HOW_TO,
            "episode_num": idx,
            "badge": "HOW-TO GUIDE",
            "hook": htitle.upper()[:34],
            "title": htitle,
            "pair": pair,
            "methodology": meth,
            "chart_mode": cmode,
            "core": core,
            "steps": _make_steps(
                ("1. THE RULE", "Start With Structure", "Identify higher-timeframe key levels", (0, 229, 255)),
                ("2. FILTER NOISE", "Wait for Liquidity", "Avoid entering in messy chop", (255, 179, 0)),
                ("3. CONFIRMATION", "Body Close Required", "Wicks alone are not confirmation", (41, 98, 255)),
                ("4. EXECUTION", "Disciplined Stop Placement", "Keep SL safely beyond invalidation", (0, 230, 118)),
                ("5. TAKEAWAY", "Repeatable Edge", "Save this checklist for live charts", (255, 215, 0)),
            ),
        })

    # 4. Why 90% Lose This Setup (16 specs x 2 pairs = 32 topics)
    for idx, (tkey, ttitle, meth, cmode, base_pair, core) in enumerate(_TRAP_SPECS):
        alt_pair = _STRATEGY_PAIRS[(idx + 2) % len(_STRATEGY_PAIRS)]
        if alt_pair == base_pair:
            alt_pair = _STRATEGY_PAIRS[(idx + 3) % len(_STRATEGY_PAIRS)]
        for pair in (base_pair, alt_pair):
            topics.append({
                "topic_key": f"trap_{tkey}_{pair.lower()}",
                "playlist": PLAYLIST_TRAPS,
                "episode_num": None,
                "badge": f"TRAP BREAKDOWN · {pair}",
                "hook": ttitle.upper()[:34],
                "title": f"{ttitle} ({pair})",
                "pair": pair,
                "methodology": meth,
                "chart_mode": cmode,
                "core": core,
                "steps": _make_steps(
                    ("1. RETAIL TRAP", "Obvious Pattern Forms", "Early traders stack stops nearby", (255, 82, 82)),
                    ("2. STOP HUNT", "Liquidity Gets Swept", "Weak hands get wicked out fast", (255, 179, 0)),
                    ("3. REAL SHIFT", "Institutional Displacement", "True direction reveals after sweep", (0, 229, 255)),
                    ("4. SMART ENTRY", "Enter on Clean Retest", "Protected stop behind sweep wick", (41, 98, 255)),
                    ("5. RESULT", "1:1.50R Clean Payoff", "Stop being the liquidity", (0, 230, 118)),
                ),
            })

    # 5. Guess Buy or Sell? (9 scenarios x 4 pairs = 36 interactive quizzes)
    for q_idx, (qkey, qname, meth, _cmode) in enumerate(_QUIZ_SCENARIOS):
        for pair in _QUIZ_PAIRS:
            disp_pair = "Gold" if pair == "XAUUSD" else pair
            topics.append({
                "topic_key": f"quiz_{qkey}_{pair.lower()}",
                "playlist": PLAYLIST_QUIZ,
                "episode_num": None,
                "badge": f"BUY OR SELL QUIZ · {pair}",
                "hook": f"BUY OR SELL? ({qname.upper()[:20]})",
                "title": f"Guess Buy or Sell? {qname} on {disp_pair}",
                "pair": pair,
                "methodology": meth,
                "chart_mode": "quiz",
                "core": f"Look closely at {disp_pair} using {qname}. Pause and comment BUY or SELL before the expansion candle prints.",
                "steps": _make_steps(
                    ("1. CHART QUIZ", "Read the Setup Zone", "Comment BUY or SELL below now!", (255, 215, 0)),
                    ("2. CLUE #1", "Check the Sweep", "Did price take liquidity first?", (255, 179, 0)),
                    ("3. CLUE #2", "Watch the Close", "Did structure shift with displacement?", (0, 229, 255)),
                    ("4. REVEAL", "Confirmed Direction", "Entry + Protected Stop Revealed", (41, 98, 255)),
                    ("5. OUTCOME", "1:1.50R Target Hit", "Did you call it right?", (0, 230, 118)),
                ),
            })

    # 6. $5,000 Trading Journal (6 specs x 4 pairs = 24 topics)
    for b_idx, (bkey, bname, meth, cmode, bcore) in enumerate(_BOT_JOURNAL_SPECS):
        for pair in ("EURUSD", "USDCAD", "USDCHF", "AUDUSD"):
            topics.append({
                "topic_key": f"bot_{bkey}_{pair.lower()}",
                "playlist": PLAYLIST_BOT_JOURNAL,
                "episode_num": None,
                "badge": f"$5K ACCOUNT JOURNAL · {pair}",
                "hook": f"$5K JOURNAL: {bname.upper()[:24]}",
                "title": f"$5,000 Trading Journal: {bname} ({pair})",
                "pair": pair,
                "methodology": meth,
                "chart_mode": cmode,
                "core": bcore,
                "steps": _make_steps(
                    ("1. HIGHER TF BIAS", "Checked 1H Structure", "Marked clean trend & key levels first", (0, 229, 255)),
                    ("2. PATIENCE · SWEEP", "Waited for Trap", "Let impatient entries get wicked out", (255, 179, 0)),
                    ("3. ENTRY · $25 RISK", "Confirmed 15M Close", "Fixed half-percent risk protects account", (41, 98, 255)),
                    ("4. MANAGEMENT", "Trailed After Expansion", "Protected gains without panicking", (0, 230, 118)),
                    ("5. RESULT · LOGGED", "Episode Stats Updated", "Follow to track the live balance", (255, 215, 0)),
                ),
            })

    return topics


CURRICULUM_TOPICS: List[Dict[str, Any]] = _build_curriculum()
CURRICULUM_BY_KEY: Dict[str, Dict[str, Any]] = {t["topic_key"]: t for t in CURRICULUM_TOPICS}


def get_topics_for_playlist(playlist_title: str) -> List[Dict[str, Any]]:
    """Returns all structured topics belonging to a given playlist in canonical order."""
    return [t for t in CURRICULUM_TOPICS if t["playlist"] == playlist_title]


def get_next_unposted_topic_for_playlist(
    playlist_title: str,
    posted_topic_keys: List[str],
    day_seed: int = 0,
    avoid_pairs: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Picks the next unposted topic in `playlist_title`:
      - Sequential order for `ICT Complete Course` (Ep. 01 -> Ep. 36) and `How-To`
      - Deterministic non-repeating rotation for Strategy / Trap / Quiz / Bot playlists
    """
    candidates = get_topics_for_playlist(playlist_title)
    if not candidates:
        return None
    posted_set = set(posted_topic_keys)
    unposted = [t for t in candidates if t["topic_key"] not in posted_set]
    if not unposted:
        # Full playlist cycle completed; wrap cleanly
        unposted = candidates

    if playlist_title in (PLAYLIST_ICT_COURSE, PLAYLIST_HOW_TO):
        return dict(unposted[0])

    # Avoid repeating the same base concept across a second pair while fresh concepts remain
    posted_concepts = {
        k.rsplit("_", 1)[0] for k in posted_set if "_" in str(k)
    }
    fresh_concepts = [
        t for t in unposted
        if str(t.get("topic_key", "")).rsplit("_", 1)[0] not in posted_concepts
    ]
    pool = fresh_concepts or unposted

    avoid_set = {str(p).upper() for p in (avoid_pairs or []) if p}
    if avoid_set:
        non_repeat_pair = [t for t in pool if str(t.get("pair", "")).upper() not in avoid_set]
        if non_repeat_pair:
            pool = non_repeat_pair

    idx = day_seed % len(pool)
    return dict(pool[idx])
