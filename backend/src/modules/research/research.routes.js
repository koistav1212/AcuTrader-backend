import { Router } from "express";
import * as researchController from "./research.controller.js";

const router = Router();

router.get("/:symbol/provenance", researchController.getProvenance);
router.get("/:symbol", researchController.getResearch);
router.post("/:symbol/refresh", researchController.refreshResearch);
router.post("/batch", researchController.getResearchBatch);

export default router;
