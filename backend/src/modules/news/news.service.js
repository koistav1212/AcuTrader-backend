import axios from "axios";
import crypto from "crypto";
import { buildCompanyMatcher } from "./companyEntity.js";

// Finnhub /company-news returns at most ~250 articles per request, newest first. For heavily
// covered tickers one request spans only the last 2–7 days of a 30-day window (measured
// 2026-12-28: NVDA 2 days, GOOGL/ANT 5, AAPL 7), so fetchFinnhub walks backwards in time.
const FINNHUB_PAGE_CAP = 240; // a response this large probably hit the cap
const FINNHUB_MAX_CALLS = parseInt(process.env.FINNHUB_NEWS_MAX_CALLS ?? "25", 10);
// Kept articles per calendar day after relevance + dedup, so a busy news day cannot crowd
// out the rest of the window and downstream scoring (FinBERT in the agent) stays bounded.
const MAX_ARTICLES_PER_DAY = parseInt(process.env.NEWS_MAX_ARTICLES_PER_DAY ?? "10", 10);

class NewsService {
  /**
   * Generates a deterministic hash for deduplication
   */
  _generateId(text) {
    return crypto.createHash("sha256").update(text || "").digest("hex");
  }

  async getNewsForSymbol(symbol, days = 30, options = {}) {
    const { audit = false } = options;
    const analysis_cutoff = new Date().toISOString();
    const window_end_date = new Date(analysis_cutoff);
    const window_start_date = new Date(window_end_date.getTime() - days * 24 * 60 * 60 * 1000);
    const window_start = window_start_date.toISOString();
    const window_end = analysis_cutoff;

    const matcher = await buildCompanyMatcher(symbol);
    const fetchStats = { finnhubCalls: 0, finnhubCapHit: false, tavilyError: null };

    const [finnhubNews, tavilyNews] = await Promise.allSettled([
      this.fetchFinnhub(symbol, days, window_start_date, window_end_date, fetchStats),
      this.fetchTavily(symbol, days, matcher.companyName, fetchStats)
    ]);

    let combined = [];
    if (finnhubNews.status === "fulfilled") combined.push(...finnhubNews.value);
    if (tavilyNews.status === "fulfilled") combined.push(...tavilyNews.value);

    let raw_articles = combined.length;
    const sourceStats = {};
    for (const a of combined) {
      const src = a.retrieval_source || "Unknown";
      if (!sourceStats[src]) sourceStats[src] = { fetched: 0, parseableDate: 0 };
      sourceStats[src].fetched++;
      if (a.published_at && !isNaN(new Date(a.published_at).getTime())) {
        sourceStats[src].parseableDate++;
      }
    }
    console.log(`[NewsService][${symbol}] Per-source fetched vs parseable published_at:`, JSON.stringify(sourceStats));
    let date_valid_articles = 0;
    let within_window = 0;
    let duplicates_removed = 0;
    let irrelevant_removed = 0;
    let out_of_window = 0;
    let invalid_date = 0;

    const noisyDomains = [
      'finance.yahoo.com/quote', 'sec.gov', 'kaggle.com', 'stocktwits.com',
      'zacks.com', 'investopedia.com', 'macrotrends.net', 'seekingalpha.com/symbol'
    ];

    const seenSignatures = new Set();
    const seenClustersByDate = new Map(); // dateStr -> Array<{ tokens: Set<string>, article_id: string, clusterId: string }>
    const allArticles = [];
    const windowArticles = [];
    const finalArticles = [];

    for (const article of combined) {
      allArticles.push(article);

      // 1. Date Validation
      if (!article.published_at) {
        invalid_date++;
        continue;
      }
      const pubDate = new Date(article.published_at);
      if (isNaN(pubDate.getTime())) {
        invalid_date++;
        continue;
      }
      date_valid_articles++;

      // 2. Window Filtering (No future dates, no older than 30 days)
      if (pubDate > window_end_date || pubDate < window_start_date) {
        out_of_window++;
        continue;
      }
      within_window++;
      windowArticles.push(article);
    }

    // Sort ascending by published_at so the earliest published article is kept in each cluster
    windowArticles.sort((a, b) => new Date(a.published_at) - new Date(b.published_at));

    const tokenize = (title) => new Set(
      (title || "").toLowerCase().replace(/[^a-z0-9\s]/g, " ").split(/\s+/).filter(Boolean)
    );
    const jaccard = (setA, setB) => {
      if (setA.size === 0 || setB.size === 0) return 0;
      let intersection = 0;
      for (const t of setA) {
        if (setB.has(t)) intersection++;
      }
      const union = setA.size + setB.size - intersection;
      return union === 0 ? 0 : intersection / union;
    };

    for (const article of windowArticles) {
      const pubDate = new Date(article.published_at);

      // 3. Relevance Filtering: the article must name the company — by ticker or by company
      // name/brand (companyEntity.js) — in its title or summary. Title mentions rank higher
      // when the per-day cap below has to choose.
      const url = (article.url || "").toLowerCase();
      const isNoisy = noisyDomains.some(domain => url.includes(domain));

      const inTitle = matcher.mentions(article.title);
      const inSummary = !inTitle && matcher.mentions(article.summary);
      article.entityMatch = inTitle ? "title" : (inSummary ? "summary" : null);

      article.isRelevant = !isNoisy && (inTitle || inSummary);
      
      if (!article.isRelevant) {
        irrelevant_removed++;
      }

      // 4. Deduplication (Exact-match pass + Jaccard >= 0.7 same-day near-duplicate pass)
      const dateStr = pubDate.toISOString().split("T")[0];
      const headlineSig = (article.title || "").toLowerCase().replace(/[^a-z0-9]/g, "");
      const sig = `${headlineSig}_${dateStr}`;
      
      article.eventClusterId = crypto.createHash("sha256").update(sig).digest("hex").substring(0, 16);
      article.articleId = article.article_id;

      if (!headlineSig || seenSignatures.has(sig)) {
        duplicates_removed++;
        article.isDuplicate = true;
        const dayClusters = seenClustersByDate.get(dateStr) || [];
        const exactMatch = dayClusters.find(c => c.sig === sig);
        article.duplicateOf = exactMatch ? exactMatch.article_id : article.eventClusterId;
      } else {
        const tokens = tokenize(article.title);
        const dayClusters = seenClustersByDate.get(dateStr) || [];
        const nearMatch = dayClusters.find(c => jaccard(tokens, c.tokens) >= 0.7);
        if (nearMatch) {
          duplicates_removed++;
          article.isDuplicate = true;
          article.duplicateOf = nearMatch.article_id;
          article.eventClusterId = nearMatch.clusterId;
        } else {
          seenSignatures.add(sig);
          dayClusters.push({ sig, tokens, article_id: article.article_id, clusterId: article.eventClusterId });
          seenClustersByDate.set(dateStr, dayClusters);
          article.isDuplicate = false;
          article.duplicateOf = null;
        }
      }

      if (article.isRelevant === true && article.isDuplicate === false) {
        finalArticles.push(article);
      }
    }

    // 5. Per-day cap: title mentions first, then most recent.
    let capped_per_day = 0;
    const byDay = new Map();
    for (const a of finalArticles) {
      const d = a.published_at.slice(0, 10);
      if (!byDay.has(d)) byDay.set(d, []);
      byDay.get(d).push(a);
    }
    const keptArticles = [];
    for (const dayArticles of byDay.values()) {
      dayArticles.sort((a, b) =>
        (b.entityMatch === "title") - (a.entityMatch === "title") ||
        new Date(b.published_at) - new Date(a.published_at)
      );
      keptArticles.push(...dayArticles.slice(0, MAX_ARTICLES_PER_DAY));
      capped_per_day += Math.max(0, dayArticles.length - MAX_ARTICLES_PER_DAY);
    }
    finalArticles.length = 0;
    finalArticles.push(...keptArticles);

    // Sort by date descending
    finalArticles.sort((a, b) => new Date(b.published_at) - new Date(a.published_at));

    const rawDates = combined.map(a => a.published_at).filter(Boolean).sort();
    const finalDays = new Set(finalArticles.map(a => a.published_at.slice(0, 10)));

    const metadata = {
      symbol,
      analysis_cutoff,
      window_start,
      window_end,
      calendar_days: days,
      raw_articles,
      date_valid_articles,
      within_window,
      duplicates_removed,
      irrelevant_removed,
      final_articles: finalArticles.length,
      final_distinct_days: finalDays.size,
      excluded: {
        irrelevant: irrelevant_removed,
        duplicates: duplicates_removed,
        outOfWindow: out_of_window,
        invalidDate: invalid_date,
        cappedPerDay: capped_per_day
      },
      entity: { company_name: matcher.companyName, names_matched: matcher.names },
      provider_counts: {
        finnhub: finnhubNews.status === "fulfilled" ? finnhubNews.value.length : 0,
        tavily: tavilyNews.status === "fulfilled" ? tavilyNews.value.length : 0,
      },
      provider_diagnostics: {
        finnhub_calls: fetchStats.finnhubCalls,
        finnhub_cap_hit_at_call_limit: fetchStats.finnhubCapHit,
        tavily_error: fetchStats.tavilyError,
      },
      raw_span: { oldest: rawDates[0] || null, newest: rawDates[rawDates.length - 1] || null },
      max_articles_per_day: MAX_ARTICLES_PER_DAY
    };
    
    // Dump Raw & Validated News if audit (and WRITE_AUDIT_FILES=true)
    if (audit && (process.env.WRITE_AUDIT_FILES || "").toLowerCase() === "true") {
      const fs = await import('fs/promises');
      const path = await import('path');
      const auditDir = path.resolve(process.cwd(), '..', 'ml_service', 'news_audit_artifacts', symbol.toUpperCase(), analysis_cutoff.split('T')[0]);
      await fs.mkdir(auditDir, { recursive: true }).catch(() => {});

      const rawDump = {
        symbol,
        analysisCutoff: analysis_cutoff,
        windowStart: window_start,
        windowEnd: window_end,
        providerCounts: {
          finnhub: finnhubNews.status === "fulfilled" ? finnhubNews.value.length : 0,
          tavily: tavilyNews.status === "fulfilled" ? tavilyNews.value.length : 0,
        },
        articles: allArticles
      };
      await fs.writeFile(path.join(auditDir, '01_raw_news.json'), JSON.stringify(rawDump, null, 2)).catch(() => {});
      
      const validDump = {
        rawCount: raw_articles,
        dateValidCount: date_valid_articles,
        withinWindowCount: within_window,
        irrelevantCount: irrelevant_removed,
        duplicateCount: duplicates_removed,
        validCount: finalArticles.length,
        articles: finalArticles
      };
      await fs.writeFile(path.join(auditDir, '02_validated_news.json'), JSON.stringify(validDump, null, 2)).catch(() => {});
    }

    return {
      metadata,
      articles: finalArticles
    };
  }

  /**
   * Fetches the whole window by walking backwards: request [from, to]; if the response looks
   * capped, move `to` back to the oldest day returned and request again, until the window is
   * covered or FINNHUB_MAX_CALLS is reached. That oldest day is requested again because the
   * cap may have cut it part-way; the repeats are removed by article id here.
   */
  async fetchFinnhub(symbol, days, window_start_date, window_end_date, stats = {}) {
    if (!process.env.FINNHUB_API_KEY) return [];
    const fromDate = window_start_date.toISOString().split("T")[0];
    let toDate = window_end_date.toISOString().split("T")[0];
    const items = new Map();
    stats.finnhubCalls = 0;

    while (stats.finnhubCalls < FINNHUB_MAX_CALLS) {
      let page;
      try {
        stats.finnhubCalls++;
        const response = await axios.get("https://finnhub.io/api/v1/company-news", {
          params: { symbol, from: fromDate, to: toDate, token: process.env.FINNHUB_API_KEY },
          timeout: 15000,
        });
        page = Array.isArray(response.data) ? response.data : [];
      } catch (err) {
        console.warn(`[NewsService][${symbol}] Finnhub fetch failed (${fromDate}..${toDate}): ${err.response?.status || err.message}`);
        break; // keep what earlier pages returned
      }

      for (const item of page) items.set(item.id ?? item.url ?? item.headline, item);
      if (page.length < FINNHUB_PAGE_CAP) break; // not capped: this range is complete

      const oldestDay = new Date(Math.min(...page.map(i => i.datetime * 1000))).toISOString().split("T")[0];
      let nextTo = oldestDay;
      if (nextTo >= toDate) {
        // A single day exceeds the cap: accept its newest ~250 and step to the previous day.
        const d = new Date(`${toDate}T00:00:00Z`);
        d.setUTCDate(d.getUTCDate() - 1);
        nextTo = d.toISOString().split("T")[0];
      }
      if (nextTo < fromDate) break;
      toDate = nextTo;
      if (stats.finnhubCalls >= FINNHUB_MAX_CALLS) stats.finnhubCapHit = true;
    }

    try {
      return [...items.values()].map(item => {
        const pubDate = new Date(item.datetime * 1000);
        return {
          article_id: this._generateId(item.url || item.headline),
          symbol,
          title: item.headline,
          summary: item.summary,
          clean_text: item.summary,
          source: item.source,
          publisher: item.source,
          url: item.url,
          canonical_url: item.url,
          published_at: isNaN(pubDate.getTime()) ? null : pubDate.toISOString(),
          ingested_at: new Date().toISOString(),
          date: isNaN(pubDate.getTime()) ? null : pubDate.toISOString().split("T")[0],
          retrieval_source: "Finnhub"
        };
      });
    } catch (err) {
      console.warn(`Finnhub fetch failed for ${symbol}`);
      return [];
    }
  }

  async fetchTavily(symbol, days, companyName = null, stats = {}) {
    if (!process.env.TAVILY_API_KEY) return [];
    // Search by ticker and company name: "NVDA (Nvidia Corp)" finds articles that never print
    // the ticker. Each category is one search (2 credits at "advanced" depth).
    const subject = companyName ? `${symbol} (${companyName})` : symbol;
    try {
      const categories = [
        "news", "earnings", "analyst", "guidance", 
        "regulation", "product", "partnership", "management"
      ];
      
      const requests = categories.map(async (cat) => {
        try {
          const response = await axios.post("https://api.tavily.com/search", {
            api_key: process.env.TAVILY_API_KEY,
            query: `${subject} ${cat} last ${days} days`,
            search_depth: "advanced",
            topic: "news",
            days,
            max_results: 15 // Increased from 3
          });
          
          if (!response.data || !response.data.results) return [];
          
          return response.data.results.map(item => {
            // NEVER fabricate publishedAt. If Tavily doesn't provide a valid date, it's null.
            const pubDate = item.published_date ? new Date(item.published_date) : new Date(NaN);
            
            return {
              article_id: this._generateId(item.url || item.title),
              symbol,
              title: item.title,
              summary: item.content,
              clean_text: item.content,
              source: "Tavily",
              publisher: "Tavily",
              url: item.url,
              canonical_url: item.url,
              published_at: isNaN(pubDate.getTime()) ? null : pubDate.toISOString(),
              ingested_at: new Date().toISOString(),
              date: isNaN(pubDate.getTime()) ? null : pubDate.toISOString().split("T")[0],
              retrieval_source: "Tavily"
            };
          });
        } catch (innerErr) {
          // Record why (e.g. 432 = plan usage limit reached) instead of failing silently.
          const status = innerErr.response?.status;
          const detail = innerErr.response?.data?.detail?.error || innerErr.response?.data?.detail || innerErr.message;
          if (!stats.tavilyError) {
            stats.tavilyError = `${status || "network"}: ${typeof detail === "string" ? detail : JSON.stringify(detail)}`.slice(0, 200);
          }
          console.warn(`Tavily fetch failed for ${symbol} category: ${cat} (${status || innerErr.message})`);
          return [];
        }
      });
      
      const resultsArray = await Promise.all(requests);
      return resultsArray.flat();
    } catch (err) {
      console.warn(`Tavily fetch failed for ${symbol}`);
      return [];
    }
  }
}

export default new NewsService();
