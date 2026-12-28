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

export async function streamAnswer(req, res) {
  const { symbol, question, days } = req.body;
  if (!symbol || !question) {
    return res.status(400).json({ success: false, message: "symbol and question are required" });
  }

  let agentResponse;
  try {
    agentResponse = await askService.streamAsk({ symbol: symbol.toUpperCase(), question, days });
  } catch (error) {
    console.error("[AskController] Agent stream request failed:", error.message);
    return res.status(502).json({ success: false, message: "Agent service is unavailable" });
  }

  res.writeHead(200, {
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache",
    Connection: "keep-alive",
  });
  if (typeof res.flushHeaders === "function") res.flushHeaders();

  const upstream = agentResponse.data;

  upstream.on("error", (error) => {
    console.error("[AskController] Agent stream errored mid-stream:", error.message);
    res.write(`data: ${JSON.stringify({ type: "error", message: "AGENT_SERVICE_UNAVAILABLE" })}\n\n`);
    res.end();
  });

  req.on("close", () => {
    upstream.destroy();
  });

  upstream.pipe(res);
}

export async function getDeskAnswer(req, res, next) {
  try {
    const { symbol, question, days } = req.body;
    if (!symbol || !question) {
      return res.status(400).json({ success: false, message: "symbol and question are required" });
    }

    const result = await askService.askDesk({ symbol: symbol.toUpperCase(), question, days });
    res.json(result);
  } catch (error) {
    if (error.message === "AGENT_SERVICE_UNAVAILABLE") {
      return res.status(502).json({ success: false, message: "Agent service is unavailable" });
    }
    next(error);
  }
}

export async function streamDeskAnswer(req, res) {
  const { symbol, question, days } = req.body;
  if (!symbol || !question) {
    return res.status(400).json({ success: false, message: "symbol and question are required" });
  }

  let agentResponse;
  try {
    agentResponse = await askService.streamAskDesk({ symbol: symbol.toUpperCase(), question, days });
  } catch (error) {
    console.error("[AskController] Desk agent stream request failed:", error.message);
    return res.status(502).json({ success: false, message: "Agent service is unavailable" });
  }

  res.writeHead(200, {
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache",
    Connection: "keep-alive",
  });
  if (typeof res.flushHeaders === "function") res.flushHeaders();

  const upstream = agentResponse.data;

  upstream.on("error", (error) => {
    console.error("[AskController] Desk agent stream errored mid-stream:", error.message);
    res.write(`data: ${JSON.stringify({ type: "error", message: "AGENT_SERVICE_UNAVAILABLE" })}\n\n`);
    res.end();
  });

  req.on("close", () => {
    upstream.destroy();
  });

  upstream.pipe(res);
}
