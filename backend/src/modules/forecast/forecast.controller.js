import { getResearch } from '../research/research.controller.js';

export async function getForecast(req, res, next) {
  return getResearch(req, res, next);
}
