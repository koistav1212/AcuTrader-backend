import marketDataService from "../market/MarketDataService.js";
import newsService from "../news/news.service.js";
import llmService from "../llm/llm.service.js";
import { computeTechnicals, computeWeeklyContext } from "./technical.util.js";
import fs from 'fs/promises';
import path from 'path';
import { NYSE_HOLIDAYS } from '../../config/nyseHolidays.js';
import { config } from '../../config/env.js';
import AnalysisResult from "../../models/analysisResult.model.js";
import Forecast from "../../models/forecast.model.js";

const FORECAST_DIR = path.join(process.cwd(), 'data', 'forecasts');
const ML_AUDIT_BASE = path.resolve(process.cwd(), '..', 'ml_service', 'news_audit_artifacts');

class ResearchService {
  // Simple CSV stringifier
  _toCSV(arr) {
    if (!arr || arr.length === 0) return '';
    const keys = Object.keys(arr[0]);
    const rows = arr.map(obj => keys.map(k => {
      let val = obj[k];
      if (val === null || val === undefined) val = '';
      return typeof val === 'string' && val.includes(',') ? `"${val}"` : val;
    }).join(','));
    return [keys.join(','), ...rows].join('\n');
  }

  _getNextTradingDays(startDateStr, numDays) {
    const nyDateFmt = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' });
    const nyWeekdayFmt = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', weekday: 'short' });

    let baseDateStr = typeof startDateStr === 'string' && /^\d{4}-\d{2}-\d{2}/.test(startDateStr)
      ? startDateStr.slice(0, 10)
      : nyDateFmt.format(new Date());

    let cursorMs = Date.parse(`${baseDateStr}T12:00:00Z`);
    if (isNaN(cursorMs)) {
      baseDateStr = nyDateFmt.format(new Date());
      cursorMs = Date.parse(`${baseDateStr}T12:00:00Z`);
    }

    const dates = [];
    while (dates.length < numDays) {
      cursorMs += 86400000;
      const d = new Date(cursorMs);
      const weekday = nyWeekdayFmt.format(d);
      const dateStr = nyDateFmt.format(d);
      if (weekday !== 'Sat' && weekday !== 'Sun' && !NYSE_HOLIDAYS.has(dateStr)) {
        dates.push(dateStr);
      }
    }
    return dates;
  }

  _getLastCompletedTradingDay(now = new Date()) {
    const nyDateFmt = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' });
    const nyWeekdayFmt = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', weekday: 'short' });
    const nyHourFmt = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: '2-digit', hour12: false });

    const todayStr = nyDateFmt.format(now);
    const nyHour = parseInt(nyHourFmt.format(now), 10);
    let cursorMs = Date.parse(`${todayStr}T12:00:00Z`);

    // If today is a trading day and NY time >= 16:00 (market close), today is the last completed trading day
    const todayWd = nyWeekdayFmt.format(new Date(cursorMs));
    if (todayWd !== 'Sat' && todayWd !== 'Sun' && !NYSE_HOLIDAYS.has(todayStr) && nyHour >= 16) {
      return todayStr;
    }

    while (true) {
      cursorMs -= 86400000;
      const d = new Date(cursorMs);
      const wd = nyWeekdayFmt.format(d);
      const ds = nyDateFmt.format(d);
      if (wd !== 'Sat' && wd !== 'Sun' && !NYSE_HOLIDAYS.has(ds)) {
        return ds;
      }
    }
  }

  verifyForecast(result, history = [], articles = [], referenceDate, extra = {}) {
    const checks = [];
    const forecastObj = result?.models?.llmSynthesis?.forecast || {};
    const days = ['day_1', 'day_2', 'day_3'];

    // 1. reference_date === last completed NYSE trading day
    const lastTradingDay = this._getLastCompletedTradingDay();
    const actualRefDate = result?.forecast_metadata?.reference_date || null;
    checks.push({
      name: 'reference_date_is_last_trading_day',
      passed: actualRefDate === lastTradingDay,
      expected: lastTradingDay,
      actual: actualRefDate
    });

    // 2. numerical_evidence.current_price === history[last].close
    const lastClose = history.length > 0 ? history[history.length - 1].close : null;
    const actualPrice = result?.numerical_evidence?.current_price ?? null;
    checks.push({
      name: 'current_price_matches_ohlcv_close',
      passed: lastClose !== null && actualPrice === lastClose,
      expected: lastClose,
      actual: actualPrice
    });

    // 3. the three forecast dates === next 3 NYSE trading days after reference_date
    const expectedForecastDates = this._getNextTradingDays(referenceDate, 3);
    const actualForecastDates = days.map(d => forecastObj?.[d]?.date || null);
    checks.push({
      name: 'forecast_dates_match_next_3_trading_days',
      passed: JSON.stringify(actualForecastDates) === JSON.stringify(expectedForecastDates),
      expected: expectedForecastDates,
      actual: actualForecastDates
    });

    // 4. newest article published_at within 48h of analysis_cutoff
    const newsCutoff = extra.newsCutoff || result?.generatedAt || new Date().toISOString();
    const cutoffMs = Date.parse(newsCutoff);
    const parsedDates = articles
      .map(a => Date.parse(a.published_at))
      .filter(t => !isNaN(t));
    const newestMs = parsedDates.length > 0 ? Math.max(...parsedDates) : null;
    const newestArticleAt = newestMs !== null ? new Date(newestMs).toISOString() : null;
    const within48h = newestMs !== null && !isNaN(cutoffMs) && (cutoffMs - newestMs) <= 48 * 3600 * 1000 && (cutoffMs - newestMs) >= 0;
    checks.push({
      name: 'newest_article_within_48h',
      passed: within48h,
      expected: `<= 48h before ${newsCutoff}`,
      actual: newestArticleAt
    });

    // 5. every cited article published_at <= analysis_cutoff (no leakage)
    const validIds = new Set(articles.map(a => a.article_id || a.articleId || a.id).filter(Boolean));
    const articleById = new Map(articles.map(a => [a.article_id || a.articleId || a.id, a]));
    const citedIds = [];
    for (const d of days) {
      const f = forecastObj?.[d];
      if (!f) continue;
      for (const id of (f.evidence_ids || [])) citedIds.push(id);
      for (const sc of ['bull', 'base', 'bear']) {
        for (const id of (f.scenarios?.[sc]?.evidence_ids || [])) citedIds.push(id);
      }
    }
    const leaked = citedIds.filter(id => {
      const art = articleById.get(id);
      if (!art?.published_at) return false;
      return Date.parse(art.published_at) > cutoffMs;
    });
    checks.push({
      name: 'no_future_article_leakage',
      passed: leaked.length === 0,
      expected: '0 articles > analysis_cutoff',
      actual: `${leaked.length} leaked`
    });

    // 6. every evidence_id in the forecast resolves to an article in that run
    const unresolved = citedIds.filter(id => !validIds.has(id));
    checks.push({
      name: 'evidence_ids_resolve',
      passed: unresolved.length === 0,
      expected: '0 unresolved evidence_ids',
      actual: unresolved.length === 0 ? `all ${citedIds.length} resolved` : unresolved
    });

    // 7. each day's probabilities sum to 1.0 +/- 0.01
    const probSums = days.map(d => {
      const p = forecastObj?.[d]?.probabilities;
      if (!p) return null;
      return Number(((p.bull_case || 0) + (p.neutral_case || 0) + (p.bear_case || 0)).toFixed(4));
    });
    const probsValid = probSums.every(s => s !== null && Math.abs(s - 1.0) <= 0.01);
    checks.push({
      name: 'probabilities_sum_to_one',
      passed: probsValid,
      expected: '1.0 +/- 0.01 for all 3 days',
      actual: probSums
    });

    // 8. direction recomputed from probabilities === stated direction
    const dirChecks = days.map(d => {
      const f = forecastObj?.[d];
      const p = f?.probabilities;
      if (!f || !p) return { day: d, ok: false, expected: null, actual: f?.direction || null };
      const maxVal = Math.max(p.bull_case || 0, p.neutral_case || 0, p.bear_case || 0);
      const winners = [];
      if ((p.bull_case || 0) === maxVal) winners.push('bullish');
      if ((p.neutral_case || 0) === maxVal) winners.push('neutral');
      if ((p.bear_case || 0) === maxVal) winners.push('bearish');
      const ok = winners.includes(f.direction);
      return { day: d, ok, expected: winners.join('|'), actual: f.direction };
    });
    checks.push({
      name: 'direction_matches_probabilities',
      passed: dirChecks.every(c => c.ok),
      expected: dirChecks.map(c => c.expected),
      actual: dirChecks.map(c => c.actual)
    });

    // 9. (bull.target - bear.target) >= 1 sigma, where sigma = referencePrice * volatility / sqrt(252) * sqrt(3)
    const refPrice = result?.numerical_evidence?.current_price || 0;
    const vol = result?.numerical_evidence?.current_volatility || 0;
    const sigma = (refPrice > 0 && vol > 0) ? (refPrice * vol / Math.sqrt(252) * Math.sqrt(3)) : null;
    const spreads = days.map(d => {
      const bullT = forecastObj?.[d]?.scenarios?.bull?.target;
      const bearT = forecastObj?.[d]?.scenarios?.bear?.target;
      return (bullT != null && bearT != null) ? Number((bullT - bearT).toFixed(4)) : null;
    });
    const spreadValid = sigma !== null && spreads.every(sp => sp !== null && sp >= sigma);
    checks.push({
      name: 'target_spread_at_least_1_sigma',
      passed: spreadValid,
      expected: sigma !== null ? `>= ${sigma.toFixed(4)}` : 'sigma unavailable',
      actual: spreads
    });

    return {
      passed: checks.every(c => c.passed),
      checks,
      generatedAt: result?.generatedAt || new Date().toISOString(),
      referenceDate,
      newsCutoff,
      newestArticleAt,
      articleCount: articles.length,
      providers: {
        responded: extra.providersResponded || [],
        completeness: extra.completeness ?? null
      }
    };
  }

  async getResearchForSymbol(symbol, options = {}) {
    const { forceML = false } = options;
    // Audit dumps and the forecast JSON copies on disk are written only with WRITE_AUDIT_FILES=true.
    const writeFiles = config.writeAuditFiles;
    const audit = Boolean(options.audit) && writeFiles;
    const symbolDir = path.join(FORECAST_DIR, symbol.toUpperCase());
    const latestFilePath = path.join(symbolDir, 'latest.json');
    
    if (!forceML) {
       try {
         const parsed = await Forecast.findOne({ symbol: symbol.toUpperCase() })
           .sort({ reference_date: -1 })
           .lean();

         if (!parsed) {
           return {
             success: false,
             status: "NO_PERSISTED_FORECAST",
             message: "No daily forecast available for this symbol. The nightly pipeline has not processed it yet."
           };
         }

         const maxAgeDays = parseInt(process.env.MAX_FORECAST_AGE_DAYS ?? '4', 10);
         const refDate = parsed?.forecast_metadata?.reference_date || parsed?.reference_date;
         const nyToday = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date());
         const ageDays = refDate
           ? Math.floor((Date.parse(`${nyToday}T00:00:00Z`) - Date.parse(`${refDate}T00:00:00Z`)) / 86400000)
           : null;
         if (ageDays === null || isNaN(ageDays) || ageDays > maxAgeDays) {
           return {
             success: false,
             status: "STALE_FORECAST",
             reference_date: refDate || null,
             age_days: ageDays
           };
         }
         return parsed;
       } catch (err) {
         return {
           success: false,
           status: "NO_PERSISTED_FORECAST",
           message: "No daily forecast available for this symbol. The nightly pipeline has not processed it yet."
         };
       }
    }

    const generatedAt = new Date().toISOString();
    const todayStr = generatedAt.split('T')[0];
    const AUDIT_DIR = path.join(ML_AUDIT_BASE, symbol.toUpperCase(), todayStr);
    
    if (audit) {
      await fs.mkdir(AUDIT_DIR, { recursive: true }).catch(() => {});
    }
    if (writeFiles) await fs.mkdir(symbolDir, { recursive: true }).catch(() => {});

    console.log(`[ResearchService] Forcing ML pipeline execution for ${symbol}... (audit=${audit})`);
    
    // Phase 1: Market Data
    const marketRes = await marketDataService.getQuote(symbol);
    const market = marketRes?.data || {};

    // Extract fundamentals explicitly
    const fundamentalKeys = [
      'currentPrice', 'open', 'high', 'low', 'previousClose', 'change', 'changePercent', 
      'volume', 'averageVolume', 'marketCap', 'pe', 'forwardPE', 'trailingPE', 'pegRatio', 
      'priceToSales', 'priceToBook', 'evToEBITDA', 'revenue', 'netIncome', 'profitMargin',
      'operatingMargin', 'returnOnEquity', 'totalCash', 'totalDebt',
      'debtToEquity', 'sector', 'industry'
    ];
    
    const fundamentals = {
      AVAILABLE: {},
      MISSING: [],
      DERIVED: {},
      NOT_APPLICABLE: [],
      STALE: []
    };
    
    fundamentalKeys.forEach(key => {
      if (market[key] !== undefined && market[key] !== null && market[key] !== 0) {
        fundamentals.AVAILABLE[key] = market[key];
      } else {
        fundamentals.MISSING.push(key);
      }
    });

    if (audit) {
      await fs.writeFile(path.join(AUDIT_DIR, '09_fundamental_context.json'), JSON.stringify(fundamentals, null, 2)).catch(() => {});
    }

    // Phase 2/3: Historical Data
    const historyRes = await marketDataService.getHistoricalData(symbol, "5y", "1d");
    const history = historyRes?.data || [];
    
    if (audit) {
      await fs.writeFile(path.join(AUDIT_DIR, '07_daily_ohlcv.csv'), this._toCSV(history)).catch(() => {});
    }

    // Phase 4: Compute Technicals & Weekly Context
    const technicals = computeTechnicals(history);
    const weeklyContext = computeWeeklyContext(history);
    
    if (audit) {
      await fs.writeFile(path.join(AUDIT_DIR, '08_weekly_6m_technical.csv'), this._toCSV(weeklyContext)).catch(() => {});
    }

    // Pipeline Gating Setup
    const pipelineStatus = {
      market: {
        status: Object.keys(fundamentals.AVAILABLE).length > 0 ? 'ready' : 'missing',
        featureCount: Object.keys(fundamentals.AVAILABLE).length
      },
      ohlcv: {
        status: history.length >= 20 ? 'ready' : 'insufficient',
        recordCount: history.length
      },
      technicals: {
        status: Object.keys(technicals).length > 5 ? 'ready' : 'partial',
        featureCount: Object.keys(technicals).length
      },
      news: {
        status: 'pending',
        recordCount: 0
      },
      forecast: { status: 'pending' },
      llm: { status: 'pending' }
    };

    // Block ONLY if strictly required data is missing
    if (pipelineStatus.market.status === 'missing' || pipelineStatus.ohlcv.status === 'insufficient') {
      const finalErr = {
        success: false,
        status: "insufficient_input_data",
        pipeline: pipelineStatus,
        data: null
      };
      if (audit) await fs.writeFile(path.join(AUDIT_DIR, '14_final_api_response.json'), JSON.stringify(finalErr, null, 2)).catch(() => {});
      return finalErr;
    }

    // DEFINE CANONICAL AS-OF DATE AND REFERENCE PRICE
    // Latest available valid history date is authoritative
    const latestOHLCV = history[history.length - 1];
    const canonicalAsOf = (latestOHLCV.date || latestOHLCV.datetime || generatedAt).split('T')[0];
    const referencePrice = latestOHLCV.close; // strictly OHLCV close
    
    // Future forecast dates
    const tradingDates = this._getNextTradingDays(canonicalAsOf, 3);
    const forecastDates = {
      day_1: tradingDates[0],
      day_2: tradingDates[1],
      day_3: tradingDates[2]
    };

    // Phase 5-8: News Pipeline
    const news = await newsService.getNewsForSymbol(symbol, 30, { audit });

    // Filter out news that comes strictly AFTER canonicalAsOf (Data Leakage Protection)
    const cutoffTime = new Date(`${canonicalAsOf}T23:59:59.999Z`).getTime();
    const validNewsArticles = (news?.articles || []).filter(article => {
      if (!article.published_at) return false;
      const articleTime = new Date(article.published_at).getTime();
      return articleTime <= cutoffTime;
    });

    pipelineStatus.news.status = validNewsArticles.length > 0 ? 'ready' : 'partial';
    pipelineStatus.news.recordCount = validNewsArticles.length;

    if (audit) {
      await fs.writeFile(path.join(AUDIT_DIR, '13_pipeline_readiness.json'), JSON.stringify(pipelineStatus, null, 2)).catch(() => {});
    }

    const forecastPayload = {
      analysis_cutoff: canonicalAsOf, // using canonical As-Of
      window_start: news?.metadata?.window_start || new Date().toISOString(),
      window_end: canonicalAsOf,
      audit
    };
    
    // Deprecated python downstream model calls removed
    const researchContext = {
      symbol,
      canonicalAsOf,
      referencePrice,
      forecastDates,
      market: fundamentals.AVAILABLE,
      historical: history.slice(-5), // Just pass last 5 days
      weekly6m: weeklyContext,
      technicals: technicals,
      news: {
        articles: validNewsArticles,
        metadata: news?.metadata || {}
      },
      models: {
        xgboost: null,
        downstream: null
      }
    };

    if (audit) {
      await fs.writeFile(path.join(AUDIT_DIR, '12_llm_context.json'), JSON.stringify(researchContext, null, 2)).catch(() => {});
    }

    // LLM Synthesis
    const llmResult = await llmService.synthesizeContext(symbol, researchContext);
    const llmSynthesis = llmResult?.data || {};
    
    // Update LLM status properly
    if (!llmResult?.success) {
      if (llmResult?.error?.stage === "json_validation") {
        pipelineStatus.llm.status = "ready";
        pipelineStatus.forecast.status = "failed";
        pipelineStatus.forecast.error = llmResult.error;
      } else {
        pipelineStatus.llm.status = "failed";
        pipelineStatus.llm.error = llmResult?.error || { code: "LLM_CALL_FAILED", message: "Unknown error" };
        pipelineStatus.forecast.status = "failed";
      }
    } else {
      pipelineStatus.llm.status = "ready";
      pipelineStatus.forecast.status = "ready"; // Marked ready if validation completely passed
    }

    pipelineStatus.llm.metadata = llmResult?.metadata || {};

    const finalResult = {
      success: pipelineStatus.forecast.status === "ready",
      symbol,
      raw_article_count: news?.metadata?.raw_articles || 0,
      valid_article_count: news?.metadata?.date_valid_articles || 0,
      deduplicated_count: news?.metadata?.duplicates_removed || 0,
      relevant_count: validNewsArticles.length,
      final_article_count: validNewsArticles.length,
      
      market_context: fundamentals,
      technical_context: technicals,
      
      numerical_evidence: {
        news_volume: validNewsArticles.length,
        current_price: referencePrice,
        current_volatility: technicals.volatility || null,
        trend_regime: (technicals.sma50 != null && technicals.sma200 != null)
          ? (technicals.sma50 > technicals.sma200 ? "Bullish" : "Bearish")
          : null,
        volume_anomaly: technicals.volumeRatio || null
      },
      
      models: {
        xgboost: null,
        newsLstm: null,
        llmSynthesis: llmSynthesis || null
      },

      forecast_metadata: {
        reference_price: referencePrice,
        reference_date: canonicalAsOf,
        forecast_horizon: "3_trading_days",
        news_evidence_count: llmSynthesis?.evidence ? llmSynthesis.evidence.length : 0,
        forecast_generated_at: generatedAt,
        llm_model: llmResult?.metadata?.model || "unknown",
        validation_status: pipelineStatus.forecast.status === "ready" ? "passed" : "failed"
      },
      
      pipelineStatus,
      generatedAt
    };

    const providersResponded = market?.source ? market.source.split('+').filter(Boolean) : [];
    const completeness = market?.dataQuality?.completeness != null
      ? Number((market.dataQuality.completeness / 100).toFixed(3))
      : null;

    finalResult.verification = this.verifyForecast(
      finalResult,
      history,
      validNewsArticles,
      canonicalAsOf,
      {
        newsCutoff: news?.metadata?.analysis_cutoff || generatedAt,
        providersResponded,
        completeness
      }
    );

    const auditArtifact = {
      testMetadata: {
        symbol,
        executedAt: generatedAt,
      },
      pipelineStatus
    };

    try {
      // Dump audit logs unconditionally
      if (audit) {
        await fs.writeFile(path.join(AUDIT_DIR, '14_final_api_response.json'), JSON.stringify(finalResult, null, 2)).catch(() => {});
        await fs.writeFile(path.join(AUDIT_DIR, 'pipeline_audit.json'), JSON.stringify(auditArtifact, null, 2)).catch(() => {});
      }

      // Persist to Mongo `forecasts` collection ONLY if forecast validation succeeded
      if (pipelineStatus.forecast.status === "ready") {
        await Forecast.findOneAndUpdate(
          { symbol: symbol.toUpperCase(), reference_date: canonicalAsOf },
          { ...finalResult, symbol: symbol.toUpperCase(), reference_date: canonicalAsOf },
          { upsert: true, new: true }
        );

        if (writeFiles) {
          await fs.writeFile(latestFilePath, JSON.stringify(finalResult, null, 2));
          // Save historical dated file
          const datedFilePath = path.join(symbolDir, `${canonicalAsOf}.json`);
          await fs.writeFile(datedFilePath, JSON.stringify(finalResult, null, 2));
        }

        console.log(`[ResearchService] Persisted new forecast for ${symbol} at ${canonicalAsOf} (${writeFiles ? "Mongo + disk" : "Mongo"})`);

        if (options.analysisRunId && options.analysisDate) {
          await AnalysisResult.findOneAndUpdate(
            { symbol, analysis_date: new Date(options.analysisDate) },
            {
              $set: {
                analysis_run_id: options.analysisRunId,
                symbol,
                analysis_date: new Date(options.analysisDate),
                market_context: fundamentals,
                technical_context: technicals,
                fundamental_context: fundamentals,
                news_context: news,
                model_outputs: null,
                forecast: null,
                llm_context: llmSynthesis ? { llmSynthesis } : null,
                llm_output: llmSynthesis || null,
                data_quality: pipelineStatus
              }
            },
            { upsert: true, new: true }
          );
        }
      } else {
        // Just save a failed run for diagnostics
        if (writeFiles) {
          const failedFilePath = path.join(symbolDir, `${canonicalAsOf}_failed.json`);
          await fs.writeFile(failedFilePath, JSON.stringify(finalResult, null, 2));
        }
        console.warn(`[ResearchService] Forecast validation failed for ${symbol}. Nothing saved${writeFiles ? `; output written to ${canonicalAsOf}_failed.json` : ""}.`);
      }

    } catch (err) {
      console.error(`[ResearchService] Failed to persist forecast for ${symbol}:`, err.message);
    }

    return finalResult;
  }
}

export default new ResearchService();
