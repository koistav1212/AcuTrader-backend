import axios from "axios";
import marketDataService from "../market/MarketDataService.js";
import { computeTechnicals } from "../research/technical.util.js";
import { config } from "../../config/env.js";

function dailyReturns(closes) {
  const returns = [];
  for (let i = 1; i < closes.length; i++) {
    returns.push((closes[i] - closes[i - 1]) / closes[i - 1]);
  }
  return returns;
}

function rollingAnnualizedVolatility(closes, window = 20) {
  const returns = dailyReturns(closes);
  const vols = [];
  for (let i = window; i <= returns.length; i++) {
    const slice = returns.slice(i - window, i);
    const mean = slice.reduce((a, b) => a + b, 0) / window;
    const variance = slice.reduce((a, b) => a + (b - mean) ** 2, 0) / window;
    vols.push(Math.sqrt(variance) * Math.sqrt(252));
  }
  return vols;
}

function percentileRank(series, value) {
  if (series.length === 0) return null;
  const below = series.filter((v) => v <= value).length;
  return Math.round((below / series.length) * 1000) / 10; // one decimal
}

class InsightsService {
  /** Tier 1 Q1: "What was NVDA's closing price on 12 December?" Exact-match lookup, no LLM. */
  async getPriceLookup(symbol, date) {
    const historyRes = await marketDataService.getHistoricalData(symbol, "1y", "1d");
    const history = historyRes?.data || [];
    const targetDate = date; // YYYY-MM-DD

    const exact = history.find((d) => (d.date || d.datetime || "").slice(0, 10) === targetDate);
    if (exact) {
      return { symbol, date: targetDate, available: true, close: exact.close, exactMatch: true };
    }

    // No bar on that exact date (weekend/holiday/future) — report the nearest prior trading day instead.
    const before = history.filter((d) => (d.date || d.datetime || "").slice(0, 10) < targetDate);
    if (before.length === 0) {
      return { symbol, date: targetDate, available: false, reason: "no trading day on or before that date within the fetched history" };
    }
    const nearest = before[before.length - 1];
    const nearestDate = (nearest.date || nearest.datetime || "").slice(0, 10);
    return {
      symbol,
      date: targetDate,
      available: true,
      exactMatch: false,
      close: nearest.close,
      nearestTradingDate: nearestDate,
      summary: `${targetDate} was not a trading day for ${symbol}; its closing price on the nearest prior trading day (${nearestDate}) was $${nearest.close}.`,
    };
  }

  /** Q5: "What's the technical setup — oversold, trending, ranging?" Pure arithmetic, no LLM. */
  async getTechnicalSetup(symbol) {
    const historyRes = await marketDataService.getHistoricalData(symbol, "1y", "1d");
    const history = historyRes?.data || [];
    if (history.length < 20) {
      return { symbol, available: false, reason: "insufficient history (<20 bars)" };
    }

    const t = computeTechnicals(history);

    let rsiState = "neutral";
    if (t.rsi14 != null) {
      if (t.rsi14 < 30) rsiState = "oversold";
      else if (t.rsi14 > 70) rsiState = "overbought";
    }

    let trendState = "ranging";
    if (t.currentPrice != null && t.sma50 != null && t.sma200 != null) {
      if (t.currentPrice > t.sma50 && t.sma50 > t.sma200) trendState = "uptrend";
      else if (t.currentPrice < t.sma50 && t.sma50 < t.sma200) trendState = "downtrend";
    }

    const atrPct = t.atr14 != null && t.currentPrice ? Math.round((t.atr14 / t.currentPrice) * 1000) / 10 : null;

    const summary =
      `${symbol} is ${rsiState}` +
      (t.rsi14 != null ? ` (RSI14=${t.rsi14.toFixed(1)})` : "") +
      `, in a ${trendState}` +
      (t.sma50 != null && t.sma200 != null ? ` (price ${t.currentPrice > t.sma50 ? "above" : "below"} the 50-day SMA, ${t.sma50 > t.sma200 ? "above" : "below"} the 200-day SMA)` : "") +
      (atrPct != null ? `, with a daily range (ATR14) of about ${atrPct}% of price.` : ".");

    return {
      symbol,
      available: true,
      rsi14: t.rsi14,
      rsiState,
      sma20: t.sma20,
      sma50: t.sma50,
      sma200: t.sma200,
      currentPrice: t.currentPrice,
      atr14: t.atr14,
      atrPctOfPrice: atrPct,
      trendState,
      summary,
    };
  }

  /** Q6: "How volatile is NVDA against its own 1-year history?" Pure arithmetic, no LLM. */
  async getVolatilityPercentile(symbol) {
    const historyRes = await marketDataService.getHistoricalData(symbol, "1y", "1d");
    const history = historyRes?.data || [];
    if (history.length < 40) {
      return { symbol, available: false, reason: "insufficient history (<40 bars) to build a 1y rolling-vol distribution" };
    }

    const closes = history.map((d) => d.close);
    const vols = rollingAnnualizedVolatility(closes, 20);
    if (vols.length === 0) {
      return { symbol, available: false, reason: "could not compute rolling volatility series" };
    }

    const currentVol = vols[vols.length - 1];
    const percentile = percentileRank(vols, currentVol);

    let descriptor = "typical";
    if (percentile >= 80) descriptor = "very high";
    else if (percentile >= 60) descriptor = "elevated";
    else if (percentile <= 20) descriptor = "very low";
    else if (percentile <= 40) descriptor = "subdued";

    return {
      symbol,
      available: true,
      currentAnnualizedVolatility: Math.round(currentVol * 1000) / 10, // as %, 1 decimal
      percentileVsOwnYear: percentile,
      descriptor,
      summary: `${symbol}'s current realized volatility (${(currentVol * 100).toFixed(1)}% annualized) sits at the ${percentile}th percentile of its own trailing-year range — ${descriptor} for this stock.`,
      sampleSize: vols.length,
    };
  }

  /** Q8: "Where does it sit vs the 52-week range and 200-day?" OHLCV + quote only, no LLM. */
  async getRangePosition(symbol) {
    const [quoteRes, historyRes] = await Promise.all([
      marketDataService.getQuote(symbol),
      marketDataService.getHistoricalData(symbol, "1y", "1d"),
    ]);
    const quote = quoteRes?.data || {};
    const history = historyRes?.data || [];

    const currentPrice = quote.currentPrice ?? (history.length ? history[history.length - 1].close : null);
    const high52 = quote.fiftyTwoWeekHigh ?? null;
    const low52 = quote.fiftyTwoWeekLow ?? null;
    const t = history.length >= 200 ? computeTechnicals(history) : {};
    const sma200 = t.sma200 ?? null;

    if (currentPrice == null || high52 == null || low52 == null) {
      return { symbol, available: false, reason: "missing currentPrice or 52-week high/low from quote data" };
    }

    const pctFromHigh = Math.round(((currentPrice - high52) / high52) * 1000) / 10;
    const pctFromLow = Math.round(((currentPrice - low52) / low52) * 1000) / 10;
    const rangePosition = high52 !== low52 ? Math.round(((currentPrice - low52) / (high52 - low52)) * 1000) / 10 : null;
    const pctFromSma200 = sma200 != null ? Math.round(((currentPrice - sma200) / sma200) * 1000) / 10 : null;

    const summaryParts = [
      `${symbol} is ${pctFromHigh}% from its 52-week high ($${high52}) and ${pctFromLow}% from its 52-week low ($${low52})`,
      rangePosition != null ? `(${rangePosition}% of the way through that range)` : null,
      pctFromSma200 != null ? `and ${pctFromSma200}% ${pctFromSma200 >= 0 ? "above" : "below"} its 200-day SMA` : null,
    ].filter(Boolean);

    return {
      symbol,
      available: true,
      currentPrice,
      fiftyTwoWeekHigh: high52,
      fiftyTwoWeekLow: low52,
      pctFromHigh,
      pctFromLow,
      rangePositionPct: rangePosition,
      sma200,
      pctFromSma200,
      summary: summaryParts.join(" ") + ".",
    };
  }

  /** Q3: "Has sentiment improved or deteriorated over 30 days?" Proxies to the agent service
   * (FinBERT lives there). Pure arithmetic once scored — no LLM call. */
  async getSentimentTrend(symbol, days = 30) {
    try {
      const response = await axios.get(`${config.agentServiceUrl}/sentiment-trend`, {
        params: { symbol, days },
        timeout: 60000,
      });
      return response.data;
    } catch (error) {
      console.error("[InsightsService] Sentiment trend request failed:", error.message);
      throw new Error("AGENT_SERVICE_UNAVAILABLE");
    }
  }

  /** Tier 2 Q6: "What were the three biggest news events for NVDA this month?" Proxies to the
   * agent (reuses score_events/rank_and_filter's scoring). No LLM call. */
  async getTopEvents(symbol, days = 30, topK = 3) {
    try {
      const response = await axios.get(`${config.agentServiceUrl}/top-events`, {
        params: { symbol, days, top_k: topK },
        timeout: 60000,
      });
      return response.data;
    } catch (error) {
      console.error("[InsightsService] Top events request failed:", error.message);
      throw new Error("AGENT_SERVICE_UNAVAILABLE");
    }
  }
}

export default new InsightsService();
