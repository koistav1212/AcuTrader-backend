import { config } from "./config/env.js";
import app from "./app.js";
import { connectDB } from "./config/db.js";
import { initDailyForecastJob, scheduleStartupForecastRun } from "./jobs/dailyForecastJob.js";

const server = app.listen(config.port, () => {
  console.log(`AcuTrader API running on http://localhost:${config.port}`);
});

// Connect to the database, then start the nightly schedule and a catch-up run that fills in
// any ticker without a fresh forecast (connectDB exits the process if it can't connect).
connectDB().then(() => {
  initDailyForecastJob();
  scheduleStartupForecastRun();
});

// Handle graceful shutdown for nodemon/pm2
process.on('SIGTERM', () => {
  server.close(() => {
    console.log('HTTP server closed');
  });
});
