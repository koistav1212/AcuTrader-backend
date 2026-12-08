import assert from 'node:assert/strict';
import researchService from '../src/modules/research/research.service.js';

// 1. Friday start: 2026-12-04 (Fri) -> Mon 2026-12-07, Tue 2026-12-08, Wed 2026-12-09
assert.deepEqual(
  researchService._getNextTradingDays('2026-12-04', 3),
  ['2026-12-07', '2026-12-08', '2026-12-09'],
  'Friday start should skip weekend'
);

// 2. Thanksgiving week: 2026-11-25 (Wed) -> skips 2026-11-26 (Thanksgiving) -> Fri 2026-11-27, Mon 2026-11-30, Tue 2026-12-01
assert.deepEqual(
  researchService._getNextTradingDays('2026-11-25', 3),
  ['2026-11-27', '2026-11-30', '2026-12-01'],
  'Thanksgiving week should skip 2026-11-26 and weekend'
);

// 3. 2026-12-24 (Thu) -> skips 2026-12-25 (Christmas) and weekend -> Mon 2026-12-28, Tue 2026-12-29, Wed 2026-12-30
assert.deepEqual(
  researchService._getNextTradingDays('2026-12-24', 3),
  ['2026-12-28', '2026-12-29', '2026-12-30'],
  '2026-12-24 should skip Christmas and weekend'
);

console.log('All _getNextTradingDays unit tests passed!');
