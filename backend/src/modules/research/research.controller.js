import fs from 'fs/promises';
import path from 'path';
import AnalysisResult from "../../models/analysisResult.model.js";
import AnalysisRun from "../../models/analysisRun.model.js";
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

export async function getResearchBatch(req, res, next) {
  try {
    const { symbols } = req.body;
    if (!symbols || !Array.isArray(symbols)) {
      return res.status(400).json({ success: false, error: "Missing or invalid symbols array" });
    }
    
    const uppercaseSymbols = symbols.map(s => s.toUpperCase());
    const results = [];

    for (const symbol of uppercaseSymbols) {
      const latestFilePath = path.join(FORECAST_DIR, symbol, 'latest.json');
      try {
        const dataStr = await fs.readFile(latestFilePath, 'utf-8');
        const data = JSON.parse(dataStr);
        results.push(data);
      } catch (err) {
        // Skip missing forecasts
      }
    }

    res.json({ success: true, data: results });
  } catch (error) {
    next(error);
  }
}
