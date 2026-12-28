import { Router } from "express";
import * as askController from "./ask.controller.js";

const router = Router();

router.post("/", askController.getAnswer);
router.post("/stream", askController.streamAnswer);
router.post("/desk", askController.getDeskAnswer);
router.post("/desk/stream", askController.streamDeskAnswer);

export default router;
