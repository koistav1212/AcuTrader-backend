import axios from "axios";

/**
 * Ticker-agnostic company entity matching for news relevance.
 *
 * An article is about a company when its title or summary names the company — by ticker
 * ("NVDA", "$NVDA", "(F)") or by name ("Nvidia", "Alphabet", "Anthropic", "Ford") — not only
 * when the literal ticker string appears. The name comes from Finnhub's company profile, so
 * this works for any symbol without a hand-maintained list; BRAND_ALIASES only adds well-known
 * brand names that differ from the legal name (Alphabet → Google).
 */

const PROFILE_TTL_MS = 24 * 60 * 60 * 1000;
const profileCache = new Map(); // symbol -> { name, fetchedAt }

// Legal-form and share-class suffixes stripped from the profile name ("Nvidia Corp" → "Nvidia").
const CORPORATE_SUFFIXES = new Set([
  "inc", "incorporated", "corp", "corporation", "co", "company", "companies", "ltd", "limited",
  "plc", "pbc", "llc", "lp", "llp", "holding", "holdings", "group", "nv", "sa", "ag", "se", "spa",
  "ab", "asa", "oyj", "kk", "bhd", "tbk", "the", "adr", "ads", "class", "a", "b", "c", "cl",
  "ordinary", "shares", "sponsored", "new", "de", "com",
]);

// First words too generic to stand alone as a company name ("General Motors" ≠ "General").
const GENERIC_FIRST_WORDS = new Set([
  "general", "american", "united", "first", "international", "national", "global", "bank",
  "royal", "new", "southern", "northern", "western", "eastern", "pacific", "atlantic", "central",
  "advanced", "applied", "digital", "energy", "health", "capital", "financial", "real", "home",
  "public", "service", "best", "big", "great", "standard", "universal", "world", "us", "china",
]);

// Brand names that news uses instead of the legal name. Keep this short: the profile name
// already covers most companies.
const BRAND_ALIASES = {
  GOOGL: ["Google"],
  GOOG: ["Google"],
  META: ["Facebook", "Instagram", "WhatsApp"],
  BRK_B: ["Berkshire"],
  "BRK.B": ["Berkshire"],
  "BRK.A": ["Berkshire"],
};

const escapeRegex = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

async function fetchCompanyName(symbol) {
  const key = symbol.toUpperCase();
  const cached = profileCache.get(key);
  if (cached && Date.now() - cached.fetchedAt < PROFILE_TTL_MS) return cached.name;

  let name = null;
  if (process.env.FINNHUB_API_KEY) {
    try {
      const res = await axios.get("https://finnhub.io/api/v1/stock/profile2", {
        params: { symbol: key, token: process.env.FINNHUB_API_KEY },
        timeout: 10000,
      });
      name = res.data?.name || null;
    } catch (err) {
      console.warn(`[CompanyEntity][${key}] profile lookup failed: ${err.response?.status || err.message}`);
    }
  }
  // Cache misses too, so a ticker with no profile does not cost a call per request.
  profileCache.set(key, { name, fetchedAt: Date.now() });
  return name;
}

/** Name variants worth matching, e.g. "Ford Motor Co" → ["Ford Motor", "Ford"]. */
export function nameVariants(companyName) {
  if (!companyName) return [];
  const words = companyName
    .replace(/[.,]/g, " ")
    .replace(/\s*-\s*(adr|ads|class [a-z]).*$/i, "")
    .split(/\s+/)
    .filter(Boolean);
  while (words.length > 1 && CORPORATE_SUFFIXES.has(words[words.length - 1].toLowerCase())) words.pop();
  if (words.length === 0) return [];

  const variants = new Set([words.join(" ")]);
  const first = words[0];
  if (words.length > 1 && first.length >= 4 && !GENERIC_FIRST_WORDS.has(first.toLowerCase())) {
    variants.add(first);
  }
  // A one-word name shorter than 3 letters ("GE") is matched as a ticker instead.
  return [...variants].filter((v) => v.replace(/\s/g, "").length >= 3);
}

/**
 * Builds a matcher for one symbol. mentions(text) is true when the text names the company.
 * Tickers match case-sensitively as whole words (news writes them in capitals, and this keeps
 * "ANT" from matching "ant" or "important"). One- and two-letter tickers ("F", "T") match only
 * in explicit ticker form — $F, (F), NYSE: F — because a bare "F" is not evidence.
 */
export async function buildCompanyMatcher(symbol) {
  const ticker = symbol.toUpperCase();
  const companyName = await fetchCompanyName(ticker);
  const names = [...new Set([...nameVariants(companyName), ...(BRAND_ALIASES[ticker] || [])])];

  const t = escapeRegex(ticker);
  const tickerPattern = ticker.length <= 2
    ? new RegExp(`(\\$${t}\\b|\\(${t}\\)|\\b(?:NYSE|NASDAQ|Nasdaq|NYSEARCA|AMEX)\\s*:\\s*${t}\\b)`)
    : new RegExp(`(\\$${t}\\b|\\b${t}\\b)`);
  const namePattern = names.length
    ? new RegExp(`\\b(${names.map(escapeRegex).join("|")})(?:'s|’s)?\\b`, "i")
    : null;

  return {
    ticker,
    companyName,
    names,
    mentions(text) {
      if (!text) return false;
      return tickerPattern.test(text) || (namePattern ? namePattern.test(text) : false);
    },
  };
}
