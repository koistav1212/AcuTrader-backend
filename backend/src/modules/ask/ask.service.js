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
}

export default new AskService();
