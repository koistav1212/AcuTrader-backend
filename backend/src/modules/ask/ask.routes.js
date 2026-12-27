import { Router } from "express";
import * as askController from "./ask.controller.js";

const router = Router();

router.post("/", askController.getAnswer);

export default router;
