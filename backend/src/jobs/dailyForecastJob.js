import cron from 'node-cron';
import AnalysisRun from '../models/analysisRun.model.js';
import Forecast from '../models/forecast.model.js';
import llmProvider from '../modules/llm/llm.provider.js';
import researchService from '../modules/research/research.service.js';
import marketDataService from '../modules/market/market.service.js';
import fs from 'fs/promises';
import path from 'path';

const ML_AUDIT_BASE = path.resolve(process.cwd(), '..', 'ml_service', 'news_audit_artifacts');
// A forecast newer than this is left alone, so a restart, a redeploy or a second cron run on
// the same day doesn't spend LLM and market-data quota redoing it.
const FRESH_HOURS = Number(process.env.FORECAST_FRESH_HOURS ?? 12);
// Failures are usually transient (provider rate limits), so they get one more try after a pause.
const RETRY_DELAY_MS = Number(process.env.FORECAST_RETRY_DELAY_MS ?? 60000);

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let isBatchRunning = false;

export async function runDailyResearchBatch({ trigger = 'cron' } = {}) {
  if (isBatchRunning) {
    console.warn(`[ResearchCron] Batch is already running. Skipping this cron execution.`);
    return;
  }
  
  isBatchRunning = true;
  const analysisDateStr = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date());
  const analysisDate = new Date(analysisDateStr);
  const pipelineVersion = 'v1.0';
  
  console.log(`[ResearchCron] Starting ${trigger} batch ${analysisDateStr}`);
  
  try {
    let symbols = [];
    const envSymbols = process.env.SYMBOLS?.trim();
    if (envSymbols) {
      symbols = envSymbols.split(',').map(s => s.trim().toUpperCase()).filter(Boolean);
      console.log(`[ResearchCron] Using SYMBOLS from env (${symbols.length}):`, symbols.join(', '));
    } else {
      try {
        console.log(`[ResearchCron] Fetching trending stocks for the day...`);
        const data = await marketDataService.getTrending();
        
        // We expect { data: [ { symbol: '...' }, ... ] } or similar
        const rawTrending = data?.data || data;
        if (Array.isArray(rawTrending)) {
          symbols = rawTrending.slice(0, 25).map(t => typeof t === 'string' ? t : t.symbol).filter(Boolean);
        }
        
        if (symbols.length === 0) {
           console.warn("[ResearchCron] Trending API returned empty array. Falling back to default list.");
           symbols = ["NVDA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "TSLA", "AMD", "NFLX", "INTC"];
        }
      } catch (apiErr) {
        console.error(`[ResearchCron] Failed to fetch trending stocks, using fallback: ${apiErr.message}`);
        symbols = ["NVDA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "TSLA", "AMD", "NFLX", "INTC"];
      }
    }
    
    // De-duplicate symbols just in case
    symbols = [...new Set(symbols)];
    
    console.log(`[ResearchCron] Found ${symbols.length} active symbols to process:`, symbols.join(", "));

    const batchDir = path.join(ML_AUDIT_BASE, `${analysisDateStr}_batch`);
    const writeFiles = (process.env.WRITE_AUDIT_FILES || '').toLowerCase() === 'true';
    if (writeFiles) await fs.mkdir(batchDir, { recursive: true });

    const freshSince = new Date(Date.now() - FRESH_HOURS * 3600 * 1000);

    const processSymbol = async (symbol, { checkFresh }) => {
      console.log(`[ResearchPipeline] ${symbol} started`);
      const startTime = Date.now();
      let status = "FAILED";

      if (checkFresh && FRESH_HOURS > 0) {
        const fresh = await Forecast.exists({ symbol, updatedAt: { $gte: freshSince } }).catch(() => null);
        if (fresh) {
          console.log(`[ResearchPipeline] ${symbol} has a forecast from the last ${FRESH_HOURS}h. Skipping.`);
          return { symbol, status: "SUCCESS", durationMs: 0, skipped: true };
        }
      }

      try {
        // Idempotency: Create or get the run
        let run = await AnalysisRun.findOne({
          symbol,
          analysis_date: analysisDate,
          pipeline_version: pipelineVersion
        });

        if (!run) {
          run = await AnalysisRun.create({
            symbol,
            analysis_date: analysisDate,
            pipeline_version: pipelineVersion,
            status: "RUNNING",
            started_at: new Date()
          });
        } else if (run.status === "SUCCESS") {
          console.log(`[ResearchPipeline] ${symbol} already succeeded today. Skipping.`);
          return { symbol, status: "SUCCESS", durationMs: 0, skipped: true };
        } else {
          // Retry
          run = await AnalysisRun.findByIdAndUpdate(run._id, {
            status: "RUNNING",
            started_at: new Date(),
            $unset: { error: 1, completed_at: 1 }
          }, { new: true });
        }

        // Execute pipeline
        const result = await researchService.getResearchForSymbol(symbol, {
          forceML: true,
          audit: true,
          analysisRunId: run._id,
          analysisDate: analysisDateStr
        });

        status = result.success ? "SUCCESS" : (result.status === "insufficient_input_data" ? "INSUFFICIENT_DATA" : "FAILED");
        
        await AnalysisRun.findByIdAndUpdate(run._id, {
          status,
          completed_at: new Date()
        });

      } catch (err) {
        console.error(`[ResearchPipeline] ❌ Exception processing ${symbol}:`, err.message);
        status = "FAILED";
        await AnalysisRun.findOneAndUpdate(
          { symbol, analysis_date: analysisDate, pipeline_version: pipelineVersion },
          { status: "FAILED", completed_at: new Date(), error: err.message }
        ).catch((updateErr) => {
          console.error(`[ResearchPipeline] Failed to mark ${symbol} as FAILED after exception:`, updateErr.message);
        });
      }

      const durationMs = Date.now() - startTime;
      console.log(`[ResearchPipeline] ${symbol} completed with status: ${status} in ${durationMs}ms`);
      return { symbol, status, durationMs };
    };

    // Once every LLM provider is out of daily quota, each further ticker would only spend its
    // market-data calls and then fail. Stop, and leave the rest to the next run.
    const quotaOut = () => llmProvider.allProvidersExhausted();
    let stoppedForQuota = false;

    const results = [];
    for (const symbol of symbols) {
      if (quotaOut()) {
        stoppedForQuota = true;
        results.push({ symbol, status: "NOT_RUN", durationMs: 0 });
        continue;
      }
      results.push(await processSymbol(symbol, { checkFresh: true }));
    }

    const failedIdx = results.map((r, i) => (r.status === "FAILED" ? i : -1)).filter((i) => i >= 0);
    if (quotaOut()) {
      stoppedForQuota = true;
    } else if (failedIdx.length > 0 && RETRY_DELAY_MS >= 0) {
      console.log(`[ResearchCron] Retrying ${failedIdx.length} failed symbol(s) in ${RETRY_DELAY_MS}ms: ${failedIdx.map((i) => results[i].symbol).join(", ")}`);
      await sleep(RETRY_DELAY_MS);
      for (const i of failedIdx) {
        if (quotaOut()) { stoppedForQuota = true; break; }
        results[i] = await processSymbol(results[i].symbol, { checkFresh: false });
      }
    }

    if (stoppedForQuota) {
      const notRun = results.filter((r) => r.status === "NOT_RUN").map((r) => r.symbol);
      console.warn(`[ResearchCron] Stopped early: every LLM provider is out of quota. Not run: ${notRun.join(", ") || "none"}.`);
    }
    
    const summary = {
      analysisDate: analysisDateStr,
      tickerCount: symbols.length,
      completed: symbols.length,
      successful: results.filter(r => r.status === "SUCCESS").length,
      skippedFresh: results.filter(r => r.skipped).length,
      partial: results.filter(r => r.status === "PARTIAL").length,
      insufficientData: results.filter(r => r.status === "INSUFFICIENT_DATA").length,
      failed: results.filter(r => r.status === "FAILED").length,
      notRun: results.filter(r => r.status === "NOT_RUN").length,
      stoppedForQuota,
      tickers: results.reduce((acc, curr) => {
        acc[curr.symbol] = { status: curr.status, durationMs: curr.durationMs };
        return acc;
      }, {})
    };

    if (writeFiles) await fs.writeFile(path.join(batchDir, 'batch_summary.json'), JSON.stringify(summary, null, 2));

    console.log(`[ResearchCron] ${trigger} batch completed.`);
    console.log(`[ResearchCron] Success: ${summary.successful} (already fresh: ${summary.skippedFresh})`);
    console.log(`[ResearchCron] Insufficient: ${summary.insufficientData}`);
    console.log(`[ResearchCron] Failed: ${summary.failed}`);
    if (summary.notRun) console.log(`[ResearchCron] Not run (LLM quota): ${summary.notRun}`);
    return summary;
    
  } catch (error) {
    console.error('[ResearchCron] Fatal error during batch execution:', error);
    return null;
  } finally {
    isBatchRunning = false;
  }
}

export function initDailyForecastJob() {
  const scheduledTz = 'America/New_York';
  console.log('[ResearchCron] Enabled');
  console.log('[ResearchCron] Schedule: 00:30 daily');
  console.log(`[ResearchCron] Timezone: ${scheduledTz}`);
  
  // 30 0 * * * = 12:30 AM every day in America/New_York
  const task = cron.schedule('30 0 * * *', () => {
    runDailyResearchBatch();
  }, { timezone: scheduledTz });

  if (typeof task?.nextDate === 'function') {
    console.log(`[ResearchCron] Next run: ${task.nextDate().toISOString()}`);
  } else {
    const nyNow = new Date().toLocaleString('en-US', { timeZone: scheduledTz });
    console.log(`[ResearchCron] Current ${scheduledTz} time: ${nyNow} (next run at 00:30 ${scheduledTz})`);
  }
}

/**
 * Fill in missing or stale forecasts as soon as the server comes up (a restart, a deploy, or a
 * Render instance waking up), instead of waiting for the next 00:30 cron. Tickers that already
 * have a fresh forecast are skipped, so this is cheap when nothing is missing.
 * Turn it off with FORECAST_ON_STARTUP=false; FORECAST_STARTUP_DELAY_MS delays it (default 15s).
 */
export function scheduleStartupForecastRun() {
  if ((process.env.FORECAST_ON_STARTUP ?? 'true').toLowerCase() === 'false') {
    console.log('[ResearchCron] Startup batch disabled (FORECAST_ON_STARTUP=false).');
    return;
  }
  const delayMs = Number(process.env.FORECAST_STARTUP_DELAY_MS ?? 15000);
  console.log(`[ResearchCron] Startup batch scheduled in ${Math.round(delayMs / 1000)}s.`);
  setTimeout(() => {
    runDailyResearchBatch({ trigger: 'startup' }).catch((err) => {
      console.error('[ResearchCron] Startup batch failed:', err);
    });
  }, delayMs).unref?.();
}
