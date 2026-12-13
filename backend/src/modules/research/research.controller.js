import fs from 'fs/promises';
import path from 'path';
import AnalysisResult from "../../models/analysisResult.model.js";
import AnalysisRun from "../../models/analysisRun.model.js";
import Forecast from "../../models/forecast.model.js";
import researchService from "./research.service.js";

const FORECAST_DIR = path.join(process.cwd(), 'data', 'forecasts');
const PIPELINE_VERSION = 'v1.0';
const inFlightRefreshes = new Map();

function getNyTodayStr() {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date());
}

export async function getResearch(req, res, next) {
  try {
    const { symbol } = req.params;
    if (!symbol) return res.status(400).json({ success: false, message: "Symbol is required" });
    const upperSymbol = symbol.toUpperCase();

    const result = await researchService.getResearchForSymbol(upperSymbol, { forceML: false });
    if (result?.status === "STALE_FORECAST") {
      const nyToday = getNyTodayStr();
      const existingSuccess = await AnalysisRun.findOne({
        symbol: upperSymbol,
        analysis_date: new Date(nyToday),
        pipeline_version: PIPELINE_VERSION,
        status: "SUCCESS"
      }).catch(() => null);

      return res.status(200).json({
        ...result,
        stale: true,
        age_days: result.age_days,
        refresh_available: !existingSuccess
      });
    }

    if (result?.status === "NO_PERSISTED_FORECAST") {
      return res.status(200).json({
        success: false,
        status: "not_ready",
        message: "No daily forecast available for this symbol. The nightly pipeline has not processed it yet."
      });
    }

    return res.json(result);
  } catch (error) {
    next(error);
  }
}

export async function refreshResearch(req, res, next) {
  try {
    const expectedToken = process.env.REFRESH_TOKEN;
    const providedToken =
      req.headers['x-refresh-token'] ||
      req.headers['refresh_token'] ||
      (req.headers.authorization?.startsWith('Bearer ') ? req.headers.authorization.slice(7) : null);

    if (!expectedToken || providedToken !== expectedToken) {
      return res.status(401).json({ success: false, message: "Unauthorized: invalid or missing REFRESH_TOKEN" });
    }

    const { symbol } = req.params;
    if (!symbol) return res.status(400).json({ success: false, message: "Symbol is required" });
    const upperSymbol = symbol.toUpperCase();

    if (inFlightRefreshes.has(upperSymbol)) {
      return res.status(200).json({ refreshed: false, reason: "IN_PROGRESS" });
    }
    inFlightRefreshes.set(upperSymbol, true);

    try {
      const nyToday = getNyTodayStr();
      const analysisDate = new Date(nyToday);

      const existingRun = await AnalysisRun.findOne({
        symbol: upperSymbol,
        analysis_date: analysisDate,
        pipeline_version: PIPELINE_VERSION
      }).catch(() => null);

      if (existingRun?.status === "SUCCESS") {
        return res.status(200).json({ refreshed: false, reason: "ALREADY_FRESH_TODAY" });
      }

      let run = existingRun;
      if (!run) {
        run = await AnalysisRun.create({
          symbol: upperSymbol,
          analysis_date: analysisDate,
          pipeline_version: PIPELINE_VERSION,
          status: "RUNNING",
          started_at: new Date()
        }).catch(() => null);
      } else {
        run = await AnalysisRun.findByIdAndUpdate(run._id, {
          status: "RUNNING",
          started_at: new Date()
        }, { new: true }).catch(() => run);
      }

      const result = await researchService.getResearchForSymbol(upperSymbol, {
        forceML: true,
        audit: true
      });

      const finalStatus = result?.success ? "SUCCESS" : (result?.status === "insufficient_input_data" ? "INSUFFICIENT_DATA" : "FAILED");
      if (run?._id) {
        await AnalysisRun.findByIdAndUpdate(run._id, {
          status: finalStatus,
          completed_at: new Date()
        }).catch(() => {});
      }

      return res.status(200).json({ refreshed: true, ...result });
    } finally {
      inFlightRefreshes.delete(upperSymbol);
    }
  } catch (error) {
    next(error);
  }
}

export async function getProvenance(req, res, next) {
  try {
    const { symbol } = req.params;
    if (!symbol) return res.status(400).json({ success: false, message: "Symbol is required" });
    const upperSymbol = symbol.toUpperCase();

    const doc = await Forecast.findOne({ symbol: upperSymbol })
      .sort({ reference_date: -1 })
      .lean();

    if (!doc) {
      return res.status(404).json({
        success: false,
        status: "NO_PERSISTED_FORECAST",
        symbol: upperSymbol
      });
    }

    const maxAgeDays = parseInt(process.env.MAX_FORECAST_AGE_DAYS ?? '4', 10);
    const refDate = doc?.forecast_metadata?.reference_date || doc?.reference_date || null;
    const nyToday = getNyTodayStr();
    const ageDays = refDate
      ? Math.floor((Date.parse(`${nyToday}T00:00:00Z`) - Date.parse(`${refDate}T00:00:00Z`)) / 86400000)
      : null;
    const stale = ageDays === null || isNaN(ageDays) || ageDays > maxAgeDays;

    const llmMeta = doc?.pipelineStatus?.llm?.metadata || {};
    const v = doc?.verification || {};
    const failedCheckNames = Array.isArray(v.checks)
      ? v.checks.filter(c => !c.passed).map(c => c.name)
      : [];

    return res.json({
      generatedAt: doc.generatedAt || doc?.forecast_metadata?.forecast_generated_at || null,
      referenceDate: refDate,
      ageDays,
      stale,
      newsCutoff: v.newsCutoff || null,
      newestArticleAt: v.newestArticleAt || null,
      articleCount: v.articleCount ?? doc.final_article_count ?? null,
      articlesUsedByLLM: doc?.forecast_metadata?.news_evidence_count ?? null,
      providersResponded: v.providers?.responded ?? [],
      completeness: v.providers?.completeness ?? null,
      llmModel: doc?.forecast_metadata?.llm_model || llmMeta.model || null,
      inputTokens: llmMeta.inputTokens ?? null,
      outputTokens: llmMeta.outputTokens ?? null,
      finishReason: llmMeta.finishReason ?? null,
      verification: {
        passed: Boolean(v.passed),
        failedChecks: failedCheckNames
      }
    });
  } catch (error) {
    next(error);
  }
}

export async function getResearchBatch(req, res, next) {
  try {
    const { symbols } = req.body;
    if (!symbols || !Array.isArray(symbols)) {
      return res.status(400).json({ success: false, error: "Missing or invalid symbols array" });
    }
    
    const uppercaseSymbols = symbols.map(s => s.toUpperCase());
    const results = [];
    const nyToday = getNyTodayStr();

    for (const symbol of uppercaseSymbols) {
      const result = await researchService.getResearchForSymbol(symbol, { forceML: false });
      if (result?.status === "NO_PERSISTED_FORECAST") continue;
      if (result?.status === "STALE_FORECAST") {
        const existingSuccess = await AnalysisRun.findOne({
          symbol,
          analysis_date: new Date(nyToday),
          pipeline_version: PIPELINE_VERSION,
          status: "SUCCESS"
        }).catch(() => null);
        results.push({
          ...result,
          symbol,
          stale: true,
          age_days: result.age_days,
          refresh_available: !existingSuccess
        });
      } else {
        results.push(result);
      }
    }

    res.json({ success: true, data: results });
  } catch (error) {
    next(error);
  }
}
