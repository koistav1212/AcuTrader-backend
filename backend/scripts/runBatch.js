// Must be the first import: ES modules run their imports before this file's own code, and the
// providers read their API keys from the environment when they load.
import "dotenv/config";

import mongoose from "mongoose";
import { runDailyResearchBatch } from "../src/jobs/dailyForecastJob.js";

const MIN_SUCCESS_RATIO = 0.6;

async function main() {
  const mongoUri = process.env.MONGODB_URI || process.env.MONGO_URI;
  if (!mongoUri) {
    console.error("[runBatch] Missing MONGODB_URI (or MONGO_URI) in environment.");
    process.exit(1);
  }

  let exitCode = 0;
  try {
    await mongoose.connect(mongoUri);
    console.log("[runBatch] Connected to MongoDB.");

    const summary = await runDailyResearchBatch();
    if (!summary || !summary.tickerCount) {
      console.error("[runBatch] Batch returned no summary or processed 0 tickers.");
      exitCode = 1;
    } else {
      const ratio = summary.successful / summary.tickerCount;
      console.log(
        `[runBatch] Summary: ${summary.successful}/${summary.tickerCount} succeeded (${(ratio * 100).toFixed(1)}%).`
      );
      if (ratio < MIN_SUCCESS_RATIO) {
        console.error(
          `[runBatch] Failure threshold breached: ${(ratio * 100).toFixed(1)}% < ${MIN_SUCCESS_RATIO * 100}%`
        );
        exitCode = 1;
      }
    }
  } catch (err) {
    console.error("[runBatch] Unhandled error:", err);
    exitCode = 1;
  } finally {
    await mongoose.disconnect().catch(() => {});
    console.log("[runBatch] Disconnected from MongoDB.");
  }

  process.exit(exitCode);
}

main();
