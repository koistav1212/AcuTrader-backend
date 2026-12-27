import insightsService from "./insights.service.js";

export async function getPriceLookup(req, res, next) {
  try {
    const { date } = req.query;
    if (!date) {
      return res.status(400).json({ success: false, message: "date query param (YYYY-MM-DD) is required" });
    }
    const result = await insightsService.getPriceLookup(req.params.symbol.toUpperCase(), date);
    res.json({ success: true, data: result });
  } catch (error) {
    next(error);
  }
}

export async function getTopEvents(req, res, next) {
  try {
    const days = parseInt(req.query.days) || 30;
    const topK = parseInt(req.query.topK) || 3;
    const result = await insightsService.getTopEvents(req.params.symbol.toUpperCase(), days, topK);
    res.json({ success: true, data: result });
  } catch (error) {
    if (error.message === "AGENT_SERVICE_UNAVAILABLE") {
      return res.status(502).json({ success: false, message: "Agent service is unavailable" });
    }
    next(error);
  }
}

export async function getTechnicalSetup(req, res, next) {
  try {
    const result = await insightsService.getTechnicalSetup(req.params.symbol.toUpperCase());
    res.json({ success: true, data: result });
  } catch (error) {
    next(error);
  }
}

export async function getVolatilityPercentile(req, res, next) {
  try {
    const result = await insightsService.getVolatilityPercentile(req.params.symbol.toUpperCase());
    res.json({ success: true, data: result });
  } catch (error) {
    next(error);
  }
}

export async function getRangePosition(req, res, next) {
  try {
    const result = await insightsService.getRangePosition(req.params.symbol.toUpperCase());
    res.json({ success: true, data: result });
  } catch (error) {
    next(error);
  }
}

export async function getSentimentTrend(req, res, next) {
  try {
    const days = parseInt(req.query.days) || 30;
    const result = await insightsService.getSentimentTrend(req.params.symbol.toUpperCase(), days);
    res.json({ success: true, data: result });
  } catch (error) {
    if (error.message === "AGENT_SERVICE_UNAVAILABLE") {
      return res.status(502).json({ success: false, message: "Agent service is unavailable" });
    }
    next(error);
  }
}
