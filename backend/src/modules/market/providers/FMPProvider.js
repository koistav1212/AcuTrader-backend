import BaseProvider from './BaseProvider.js';
import axios from 'axios';

export default class FMPProvider extends BaseProvider {
  constructor() {
    super('fmp');
    this.apiKey = process.env.FMP_API_KEY;
    this.baseUrl = 'https://financialmodelingprep.com/stable';
  }

  async getQuote(symbol) {
    return null;
  }

  async getFundamentals(symbol) {
    return null;
  }

  /**
   * Returns raw FMP /quote, /profile, /key-metrics-ttm and /ratios-ttm data
   * merged, used by the quote aggregator in MarketDataService. Profile and
   * ratio fetch failures don't block the quote.
   */
  async getQuoteRaw(symbol) {
    if (!this.apiKey) {
      this.lastErrorReason = 'NO_API_KEY';
      return null;
    }
    try {
      const [quoteRes, profileRes, keyMetricsRes, ratiosRes, dividendsRes, earningsRes, priceTargetRes] = await Promise.allSettled([
        axios.get(`${this.baseUrl}/quote`, { params: { symbol, apikey: this.apiKey }, timeout: 8000 }),
        axios.get(`${this.baseUrl}/profile`, { params: { symbol, apikey: this.apiKey }, timeout: 8000 }),
        axios.get(`${this.baseUrl}/key-metrics-ttm`, { params: { symbol, apikey: this.apiKey }, timeout: 8000 }),
        axios.get(`${this.baseUrl}/ratios-ttm`, { params: { symbol, apikey: this.apiKey }, timeout: 8000 }),
        axios.get(`${this.baseUrl}/dividends`, { params: { symbol, apikey: this.apiKey }, timeout: 8000 }),
        axios.get(`${this.baseUrl}/earnings`, { params: { symbol, apikey: this.apiKey }, timeout: 8000 }),
        axios.get(`${this.baseUrl}/price-target-summary`, { params: { symbol, apikey: this.apiKey }, timeout: 8000 })
      ]);

      const quoteData = quoteRes.status === 'fulfilled' ? quoteRes.value.data?.[0] : null;
      if (!quoteData) {
        const status = quoteRes.status === 'rejected' ? quoteRes.reason?.response?.status : null;
        this.lastErrorReason = status === 429 ? 'RATE_LIMITED' : (status ? `HTTP_${status}` : 'EMPTY_RESPONSE');
        return null;
      }

      const profileData = profileRes.status === 'fulfilled' ? profileRes.value.data?.[0] : null;
      const keyMetricsData = keyMetricsRes.status === 'fulfilled' ? keyMetricsRes.value.data?.[0] : null;
      const ratiosData = ratiosRes.status === 'fulfilled' ? ratiosRes.value.data?.[0] : null;
      const dividendsData = dividendsRes.status === 'fulfilled' ? dividendsRes.value.data?.[0] : null;
      const earningsData = earningsRes.status === 'fulfilled' ? earningsRes.value.data?.[0] : null;
      const priceTargetData = priceTargetRes.status === 'fulfilled' ? priceTargetRes.value.data?.[0] : null;

      this.lastErrorReason = null;
      return {
        ...quoteData,
        symbol,
        profile: profileData || null,
        keyMetrics: keyMetricsData || null,
        ratios: ratiosData || null,
        latestDividend: dividendsData || null,
        latestEarnings: earningsData || null,
        priceTargetSummary: priceTargetData || null
      };
    } catch (error) {
      const status = error.response?.status;
      this.lastErrorReason = status === 429 ? 'RATE_LIMITED' : (status ? `HTTP_${status}` : 'PARSE_FAILED');
      console.error(`[FMPProvider] getQuoteRaw error for ${symbol}:`, error.message);
      return null;
    }
  }
}
