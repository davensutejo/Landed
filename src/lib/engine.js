// Deterministic landed-cost engine + seeded Monte Carlo (browser mirror of the
// Python engine in landed/engine.py). No LLM touches anything in this file.
//
// Per kept unit (destination currency):
//   P  gross list price (VAT-inclusive for EU B2C)
//   N  net revenue = P / (1 + vat)
//   G  goods cost  = (COGS + freight) / fx + duty          (EUR per unit)
//   r  return rate (returned units written off, so 1/(1-r) parcels ship per kept sale;
//      goods, advertising and outbound fulfilment are paid on every shipped parcel)
//   F  platform fee = feeRate * P + feeFixed
//   R  returns drag = (G + adRate * P + fulfilmentFee) * r / (1 - r)
//   π  profit = N − F − payoutRate * N − (G + adRate * P + fulfilmentFee) / (1 − r)
//   m  margin = π / N
// Because π is linear in P, the price that hits target margin m* is closed-form:
//   denom = 1/(1+vat) − feeRate − payoutRate/(1+vat) − adRate/(1−r) − m*/(1+vat)
//   P* = ((G + fulfilmentFee)/(1 − r) + feeFixed) / denom

export function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function normal(rand) {
  let u = 0;
  while (u === 0) u = rand();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * rand());
}

// Marsaglia–Tsang gamma sampler for any k > 0 (boosts k < 1 via Gamma(k+1) * U^(1/k)).
function gamma(rand, k) {
  if (k < 1) {
    let u = 0;
    while (u === 0) u = rand();
    return gamma(rand, k + 1) * Math.pow(u, 1 / k);
  }
  const d = k - 1 / 3;
  const c = 1 / Math.sqrt(9 * d);
  for (;;) {
    let x, v;
    do {
      x = normal(rand);
      v = 1 + c * x;
    } while (v <= 0);
    v = v * v * v;
    const u = rand();
    if (u < 1 - 0.0331 * x ** 4) return d * v;
    if (Math.log(u) < 0.5 * x * x + d * (1 - v + Math.log(v))) return d * v;
  }
}

function beta(rand, a, b) {
  if (a <= 0) return 0;
  if (b <= 0) return 1 - 1e-9;
  const x = gamma(rand, a);
  return Math.min(x / (x + gamma(rand, b)), 1 - 1e-9);
}

function quantile(sorted, q) {
  const i = (sorted.length - 1) * q;
  const lo = Math.floor(i);
  const hi = Math.ceil(i);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (i - lo);
}

// Same refusals as the Python engine: never return a number it cannot stand behind.
export class EngineError extends Error {}

const feeFixed = (p) => p.feeFixed ?? 0;                // per-order platform fee, EUR
const adRate = (p) => p.adRate ?? 0;                    // advertising share of gross sales
const payoutRate = (p) => p.payoutRate ?? 0;            // payout & conversion fee share of net revenue
const fulfilmentFee = (p) => p.fulfilmentFee ?? 0;      // per-order fulfilment fee, EUR
const flatThreshold = (p) => p.flatThreshold ?? 150;    // EU flat EUR 3 regime intrinsic ceiling

function chargeableWeight(p) {
  if (Array.isArray(p.dimsCm) && p.dimsCm.length === 3) {
    const [l, w, h] = p.dimsCm;
    const divisor = p.volumetricDivisor ?? 6000;
    const vol = (l * w * h) / divisor;
    return Math.max(p.weightKg, vol);
  }
  return p.weightKg;
}

function meanReturn(p) {
  return p.returnAlpha / (p.returnAlpha + p.returnBeta);
}

function keptPct(p) {
  return p.feeRate + payoutRate(p) / (1 + p.vat);
}

function denom(p, r = meanReturn(p)) {
  if (!(p.targetMargin > 0 && p.targetMargin < 0.8)) throw new EngineError('target margin must be between 0 and 0.8');
  const d = 1 / (1 + p.vat) - keptPct(p) - adRate(p) / (1 - r) - p.targetMargin / (1 + p.vat);
  if (d <= 0) throw new EngineError('Target margin is unreachable with these fee, advertising, return and VAT rates');
  return d;
}

// Deterministic point estimate (mean FX, mean return rate).
export function waterfall(p, { categories }) {
  const fx = p.fxMean;
  const r = meanReturn(p);
  const kg = chargeableWeight(p);
  const cogs = p.cogsCny / fx;
  const freight = (p.freightCnyPerKg * kg) / fx;
  const duty = p.eu3PerCategory * categories;
  const G = cogs + freight + duty;
  const fulfil = fulfilmentFee(p);
  const price = ((G + fulfil) / (1 - r) + feeFixed(p)) / denom(p, r);
  const net = price / (1 + p.vat);
  if (net > flatThreshold(p)) {
    // Above EUR 150 intrinsic value (excl. VAT) conventional duty applies; like the backend, abstain.
    throw new EngineError(
      `The VAT-excluded value would be about EUR ${Math.round(net)} (gross EUR ${Math.round(price)}), above the EUR ${flatThreshold(p)} intrinsic-value ceiling of the flat EUR 3 duty`
    );
  }
  const vat = price - net;
  const fee = p.feeRate * price + feeFixed(p);
  const ads = adRate(p) * price;
  const payout = payoutRate(p) * net;
  const returns = ((G + ads + fulfil) * r) / (1 - r);
  const margin = net - fee - payout - (G + ads + fulfil) / (1 - r);
  const rawSteps = [
    { key: 'cogs', label: 'COGS', value: cogs, src: null },
    { key: 'freight', label: 'Freight', value: freight, src: 'freight' },
    { key: 'duty', label: `EU €3 × ${categories}`, value: duty, src: 'eu3' },
    { key: 'returns', label: 'Returns', value: returns, src: 'returns' },
    { key: 'fee', label: 'Platform fee', value: fee, src: 'fee' },
    { key: 'ads', label: 'Advertising', value: ads, src: null },
    { key: 'fulfilment', label: 'Fulfilment', value: fulfil, src: null },
    { key: 'payout', label: 'Payout fee', value: payout, src: null },
    { key: 'vat', label: `VAT ${+(p.vat * 100).toFixed(1)}%`, value: vat, src: 'deVat' },
    { key: 'margin', label: 'Margin', value: margin, src: null }
  ];
  return {
    price,
    net,
    marginPct: margin / net,
    chargeableWeightKg: kg,
    steps: rawSteps.filter((s) => Math.abs(s.value) > 1e-9)
  };
}

// Monte Carlo over lognormal FX and Beta return rate. Returns the margin distribution at a
// fixed list price, plus the 95% risk-buffered floor price.
export function simulate(p, { categories, price }) {
  const rand = mulberry32(p.seed + categories);
  const n = p.paths;
  const margins = new Float64Array(n);
  const required = new Float64Array(n);
  const kg = chargeableWeight(p);
  const net = price / (1 + p.vat);
  const kPct = keptPct(p);
  const fixed = feeFixed(p);
  const ads = adRate(p);
  const fulfil = fulfilmentFee(p);
  const baseD = 1 / (1 + p.vat) - kPct - p.targetMargin / (1 + p.vat);
  let losses = 0;
  for (let i = 0; i < n; i++) {
    const fx = p.fxMean * Math.exp(p.fxSd * normal(rand));
    const r = beta(rand, p.returnAlpha, p.returnBeta);
    const inv = 1 / (1 - r);
    const G = (p.cogsCny + p.freightCnyPerKg * kg) / fx + p.eu3PerCategory * categories;
    const profit = net - kPct * price - fixed - (G + ads * price + fulfil) * inv;
    margins[i] = profit / net;
    const dPath = baseD - ads * inv;
    required[i] = dPath > 1e-9 ? ((G + fulfil) * inv + fixed) / dPath : Infinity;
    if (profit < 0) losses++;
  }
  margins.sort();
  required.sort();
  const q95 = quantile(required, 0.95);
  return {
    margins,
    p5: quantile(margins, 0.05),
    p50: quantile(margins, 0.5),
    pBelowTarget: margins.filter((m) => m < p.targetMargin).length / n,
    pLoss: losses / n,
    floor95: Number.isFinite(q95) ? q95 : null
  };
}

// Deterministic shock table at a fixed price.
export function stress(p, { categories, price }) {
  const margin = (q) => {
    const net = price / (1 + q.vat);
    const r = meanReturn(q);
    const kg = chargeableWeight(q);
    const G = (q.cogsCny + q.freightCnyPerKg * kg) / q.fxMean + q.eu3PerCategory * categories;
    return (net - keptPct(q) * price - feeFixed(q) - (G + adRate(q) * price + fulfilmentFee(q)) / (1 - r)) / net;
  };
  const baseRet = meanReturn(p);
  const stressRet = Math.min(0.95, Math.max(0.15, baseRet + 0.1));
  const rows = [
    { label: 'Base case', m: margin(p) },
    { label: 'CNY +5% vs destination currency', m: margin({ ...p, fxMean: p.fxMean * 0.95 }) },
    { label: `Return rate ${Math.round(stressRet * 100)}%`, m: margin({ ...p, returnAlpha: 100 * stressRet, returnBeta: 100 * (1 - stressRet) }) },
    { label: 'Freight +30% (peak season)', m: margin({ ...p, freightCnyPerKg: p.freightCnyPerKg * 1.3 }) }
  ];
  if (adRate(p) > 0) {
    rows.push({ label: `Advertising +5 points (${Math.round((adRate(p) + 0.05) * 100)}% of sales)`, m: margin({ ...p, adRate: adRate(p) + 0.05 }) });
  }
  rows.push({ label: 'Add a different kind of item, e.g. a free gift (+EUR 3 duty)', m: margin({ ...p, eu3PerCategory: p.eu3PerCategory + 3 / categories }) });
  return rows;
}
