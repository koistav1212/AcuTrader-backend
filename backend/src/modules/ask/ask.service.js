import axios from "axios";
import { config } from "../../config/env.js";

class AskService {
  constructor() {
    this.baseUrl = config.agentServiceUrl;
  }

  async askAgent({ symbol, question, days }) {
    try {
      const response = await axios.post(
        `${this.baseUrl}/ask`,
        { symbol, question, days },
        { timeout: 120000 }
      );
      return response.data;
    } catch (error) {
      console.error("[AskService] Agent request failed:", error.message);
      if (error.response) {
        console.error("[AskService] Agent error data:", error.response.data);
      }
      throw new Error("AGENT_SERVICE_UNAVAILABLE");
    }
  }

  async streamAsk({ symbol, question, days }) {
    return axios.post(
      `${this.baseUrl}/ask/stream`,
      { symbol, question, days },
      { responseType: "stream", timeout: 120000 }
    );
  }

  // Research-desk variant: 3 parallel analysts + researcher + skeptic (worst case ~13 LLM
  // calls vs. the original /ask's 1-2), so it gets a longer timeout than askAgent/streamAsk.
  // Root-caused live: with the desk graph's primary model now a local Ollama model (CPU-bound
  // on an 8GB machine shared with everything else running), a legitimately-progressing run
  // was being killed by this timeout well before it finished — the stream showed real node
  // events (analysts actually running) but got cut off mid-flight, which the frontend then
  // showed identically to a clean completion. 900s gives local inference realistic headroom;
  // raise further (or move to a websocket/keepalive model) if local runs still exceed it.
  async askDesk({ symbol, question, days }) {
    try {
      const response = await axios.post(
        `${this.baseUrl}/ask/desk`,
        { symbol, question, days },
        { timeout: 900000 }
      );
      return response.data;
    } catch (error) {
      console.error("[AskService] Desk agent request failed:", error.message);
      if (error.response) {
        console.error("[AskService] Desk agent error data:", error.response.data);
      }
      throw new Error("AGENT_SERVICE_UNAVAILABLE");
    }
  }

  async streamAskDesk({ symbol, question, days }) {
    return axios.post(
      `${this.baseUrl}/ask/desk/stream`,
      { symbol, question, days },
      { responseType: "stream", timeout: 900000 }
    );
  }
}

export default new AskService();
