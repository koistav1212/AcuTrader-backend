import askService from "./ask.service.js";

export async function getAnswer(req, res, next) {
  try {
    const { symbol, question, days } = req.body;
    if (!symbol || !question) {
      return res.status(400).json({ success: false, message: "symbol and question are required" });
    }

    const result = await askService.askAgent({ symbol: symbol.toUpperCase(), question, days });
    res.json(result);
  } catch (error) {
    if (error.message === "AGENT_SERVICE_UNAVAILABLE") {
      return res.status(502).json({ success: false, message: "Agent service is unavailable" });
    }
    next(error);
  }
}
