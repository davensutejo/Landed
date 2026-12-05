import test from 'node:test';
import assert from 'node:assert/strict';

import { waterfall, simulate, stress, EngineError } from '../../src/lib/engine.js';
import { DEMO } from '../../src/data/landed.js';

const approx = (actual, expected, tol = 0.01) => {
  assert.ok(
    Math.abs(actual - expected) <= tol,
    `expected ${actual} to be within ${tol} of ${expected}`
  );
};

test('demo SKU matches Python engine (1 and 2 categories)', () => {
  const one = waterfall(DEMO, { categories: 1 });
  const two = waterfall(DEMO, { categories: 2 });
  approx(one.price, 26.54, 0.01);
  approx(two.price, 33.33, 0.01);
  approx(two.price - one.price, 6.79, 0.01);
  approx(one.marginPct, 0.25, 1e-4);
  const sum = two.steps.reduce((acc, s) => acc + s.value, 0);
  approx(sum, two.price, 0.01);
});

test('phone case 1-pack and 2-pack match landing page copy', () => {
  const base = { ...DEMO, cogsCny: 6, weightKg: 0.05 };
  const single = waterfall(base, { categories: 1 });
  const pack2 = waterfall({ ...base, cogsCny: 12, weightKg: 0.1 }, { categories: 1 });
  approx(single.price, 9.3, 0.01);
  approx(pack2.price / 2, 5.9, 0.01);
});

test('full cost stack (ads, payout, fulfilment) and true 1/(1-r) return accounting', () => {
  const full = {
    ...DEMO,
    cogsCny: 20,
    weightKg: 0.3,
    returnAlpha: 25,
    returnBeta: 75,
    adRate: 0.12,
    payoutRate: 0.01,
    fulfilmentFee: 3.2
  };
  const wf = waterfall(full, { categories: 1 });
  const byKey = Object.fromEntries(wf.steps.map((s) => [s.key, s.value]));
  approx(wf.marginPct, 0.25, 1e-4);
  approx(byKey.ads, 0.12 * wf.price, 0.01);
  approx(byKey.fulfilment, 3.2, 0.01);
  approx(byKey.payout, 0.01 * wf.net, 0.01);
  const shipped = byKey.cogs + byKey.freight + byKey.duty + byKey.ads + byKey.fulfilment;
  approx(byKey.returns, shipped * (0.25 / 0.75), 0.01);
  const total = wf.steps.reduce((acc, s) => acc + s.value, 0);
  approx(total, wf.price, 0.01);
});

test('volumetric weight applies when box is bulky and ignores dense box', () => {
  const plain = waterfall({ ...DEMO, weightKg: 0.3 }, { categories: 1 });
  const bulky = waterfall({ ...DEMO, weightKg: 0.3, dimsCm: [30, 25, 20] }, { categories: 1 });
  const dense = waterfall({ ...DEMO, weightKg: 0.6, dimsCm: [10, 10, 5] }, { categories: 1 });
  const plainDense = waterfall({ ...DEMO, weightKg: 0.6 }, { categories: 1 });
  assert.equal(bulky.chargeableWeightKg, 2.5);
  assert.ok(bulky.price > plain.price);
  assert.equal(dense.chargeableWeightKg, 0.6);
  approx(dense.price, plainDense.price, 1e-9);
});

test('return rate 0% and small Beta shape (< 1) run cleanly without crash or hang', () => {
  for (const [a, b] of [
    [0, 100],
    [0.25, 99.75]
  ]) {
    const p = { ...DEMO, returnAlpha: a, returnBeta: b, paths: 1000 };
    const wf = waterfall(p, { categories: 1 });
    const sim = simulate(p, { categories: 1, price: wf.price });
    const st = stress(p, { categories: 1, price: wf.price });
    assert.ok(Number.isFinite(wf.price) && wf.price > 0);
    assert.ok(Number.isFinite(sim.p5) && Number.isFinite(sim.p50));
    assert.ok(sim.floor95 === null || sim.floor95 > wf.price);
    assert.ok(st.every((r) => Number.isFinite(r.m)));
  }
});

test('EU EUR 150 ceiling checks VAT-excluded intrinsic value', () => {
  // Choose COGS that lands between EUR 150 gross and EUR 178.50 gross (19% VAT -> intrinsic <= 150)
  const mid = waterfall({ ...DEMO, cogsCny: 460, weightKg: 1.0 }, { categories: 1 });
  assert.ok(mid.price > 150 && mid.net <= 150);
  // Above EUR 150 intrinsic value must refuse
  assert.throws(
    () => waterfall({ ...DEMO, cogsCny: 600, weightKg: 1.0 }, { categories: 1 }),
    EngineError
  );
});

test('unreachable target margin throws EngineError', () => {
  assert.throws(
    () => waterfall({ ...DEMO, feeRate: 0.5, targetMargin: 0.5 }, { categories: 1 }),
    EngineError
  );
});

test('Monte Carlo is deterministic and coherent', () => {
  const wf = waterfall(DEMO, { categories: 2 });
  const a = simulate(DEMO, { categories: 2, price: wf.price });
  const b = simulate(DEMO, { categories: 2, price: wf.price });
  assert.equal(a.p5, b.p5);
  assert.equal(a.floor95, b.floor95);
  assert.ok(a.p5 < a.p50);
  assert.ok(a.floor95 > wf.price);
  assert.ok(a.pBelowTarget > 0.3 && a.pBelowTarget < 0.7);
});
