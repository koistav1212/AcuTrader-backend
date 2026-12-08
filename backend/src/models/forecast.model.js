import mongoose from "mongoose";

const forecastSchema = new mongoose.Schema(
  {
    symbol: { type: String, required: true },
    reference_date: { type: String, required: true }
  },
  {
    timestamps: true,
    strict: false,
    collection: "forecasts"
  }
);

forecastSchema.index({ symbol: 1, reference_date: 1 }, { unique: true });
forecastSchema.index({ createdAt: 1 }, { expireAfterSeconds: 90 * 24 * 60 * 60 });

export default mongoose.models.Forecast || mongoose.model("Forecast", forecastSchema);
