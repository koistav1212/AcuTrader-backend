import { Router } from "express";
import * as insightsController from "./insights.controller.js";

const router = Router();

router.get("/price-lookup/:symbol", insightsController.getPriceLookup);
router.get("/top-events/:symbol", insightsController.getTopEvents);
router.get("/technical-setup/:symbol", insightsController.getTechnicalSetup);
router.get("/volatility-percentile/:symbol", insightsController.getVolatilityPercentile);
router.get("/range-position/:symbol", insightsController.getRangePosition);
router.get("/sentiment-trend/:symbol", insightsController.getSentimentTrend);

export default router;
