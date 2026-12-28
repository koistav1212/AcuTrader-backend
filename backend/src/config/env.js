import dotenv from "dotenv";
dotenv.config();

export const config = {
  port: process.env.PORT || 4000,
  dbUrl: process.env.DATABASE_URL,
  jwtSecret: process.env.JWT_SECRET,
  alphaKey: process.env.ALPHA_VANTAGE_KEY,

  twelveKey: process.env.TWELVEDATA_KEY,
  mongoUri: process.env.MONGODB_URI || process.env.MONGO_URI,
  
  // Debug files the forecast pipeline can write: per-ticker audit dumps under
  // ml_service/news_audit_artifacts/ and forecast copies under backend/data/forecasts/. Nothing
  // reads them back (forecasts are served from MongoDB), so they are off unless asked for.
  writeAuditFiles: (process.env.WRITE_AUDIT_FILES || "").toLowerCase() === "true",

  agentServiceUrl: process.env.AGENT_SERVICE_URL || "http://localhost:8100",
  backendUrl: process.env.BACKEND_URL || (process.env.NODE_ENV === "production" ? "https://acutrader-backend.onrender.com" : "http://localhost:4000")
};
