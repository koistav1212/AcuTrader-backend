import BaseProvider from './BaseProvider.js';
import axios from 'axios';
import { normalizeQuote } from '../transformers/marketDataNormalizer.js';

export default class FinnhubProvider extends BaseProvider {
  static SLOW_CACHE_MS = 60 * 60 * 1000;

  constructor() {
    super('finnhub');
    this.apiKey = process.env.FINNHUB_API_KEY;
    this.baseUrl = 'https://finnhub.io/api/v1';
  }

  async getQuote(symbol) {
    if (!this.apiKey) {
      this.lastErrorReason = 'NO_API_KEY';
      return null;
    }
    try {
      const response = await axios.get(`${this.baseUrl}/quote`, {
        params: { symbol, token: this.apiKey }
      });
      const data = response.data;
      if (!data || (data.c === 0 && data.h === 0)) {
        this.lastErrorReason = 'EMPTY_RESPONSE';
        return null;
      }
      data.symbol = symbol;
      this.lastErrorReason = null;
      return normalizeQuote(data, this.name);
    } catch (error) {
      const status = error.response?.status;
      this.lastErrorReason = status === 429 ? 'RATE_LIMITED' : (status ? `HTTP_${status}` : 'PARSE_FAILED');
      console.error(`[FinnhubProvider] getQuote error for ${symbol} (${this.lastErrorReason}):`, error.message);
      return null;
    }
  }

  async getFundamentals(symbol) {
    return null;
  }

  /** GET with a per-instance, per-symbol cache for endpoints that change slowly. */
  async _cachedGet(cacheKey, path, params) {
    this._slowCache = this._slowCache || new Map();
    const hit = this._slowCache.get(cacheKey);
    if (hit && hit.expires > Date.now()) return hit.response;
    const response = await axios.get(`${this.baseUrl}${path}`, { params: { ...params, token: this.apiKey }, timeout: 8000 });
    this._slowCache.set(cacheKey, { response, expires: Date.now() + FinnhubProvider.SLOW_CACHE_MS });
    return response;
  }

  /**
   * Returns the raw Finnhub /quote response merged with /stock/profile2, /stock/metric,
   * /stock/recommendation and /calendar/earnings, used by the quote aggregator in
   * MarketDataService. Failures of anything but /quote don't block the quote.
   */
  async getQuoteRaw(symbol) {
    if (!this.apiKey) {
      this.lastErrorReason = 'NO_API_KEY';
      return null;
    }
    try {
      // Earnings calendar window: today through ~5 months out, enough to cover the next report.
      const today = new Date();
      const to = new Date(today.getTime() + 150 * 24 * 60 * 60 * 1000);
      const ymd = (d) => d.toISOString().slice(0, 10);
      // Only /quote changes minute to minute. The other four change daily at most, so they're
      // cached for an hour: the free tier allows 60 calls/minute and a quote would otherwise cost 5.
      const slow = (key, path, params) => this._cachedGet(`${key}:${symbol}`, path, params);
      const [quoteRes, profileRes, metricRes, recommendationRes, earningsRes] = await Promise.allSettled([
        axios.get(`${this.baseUrl}/quote`, { params: { symbol, token: this.apiKey }, timeout: 8000 }),
        slow('profile', '/stock/profile2', { symbol }),
        slow('metric', '/stock/metric', { symbol, metric: 'all' }),
        slow('recommendation', '/stock/recommendation', { symbol }),
        slow('earnings', '/calendar/earnings', { symbol, from: ymd(today), to: ymd(to) })
      ]);

      const quoteData = quoteRes.status === 'fulfilled' ? quoteRes.value.data : null;
      if (!quoteData || (quoteData.c === 0 && quoteData.h === 0)) {
        const status = quoteRes.status === 'rejected' ? quoteRes.reason?.response?.status : null;
        this.lastErrorReason = status === 429 ? 'RATE_LIMITED' : (status ? `HTTP_${status}` : 'EMPTY_RESPONSE');
        return null; // Invalid symbol / no quote data
      }

      const profileData = profileRes.status === 'fulfilled' ? profileRes.value.data : null;
      const metricData = metricRes.status === 'fulfilled' ? metricRes.value.data?.metric : null;
      const recommendations = recommendationRes.status === 'fulfilled' && Array.isArray(recommendationRes.value.data)
        ? recommendationRes.value.data : null;
      const earningsCalendar = earningsRes.status === 'fulfilled'
        ? earningsRes.value.data?.earningsCalendar || null : null;

      this.lastErrorReason = null;
      return {
        ...quoteData,
        symbol,
        profile: profileData || null,
        metric: metricData || null,
        recommendations,
        earningsCalendar
      };
    } catch (error) {
      const status = error.response?.status;
      this.lastErrorReason = status === 429 ? 'RATE_LIMITED' : (status ? `HTTP_${status}` : 'PARSE_FAILED');
      console.error(`[FinnhubProvider] getQuoteRaw error for ${symbol}:`, error.message);
      return null;
    }
  }
}
