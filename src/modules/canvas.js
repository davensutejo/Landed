import gsap from 'gsap';
import { Draggable } from 'gsap/Draggable';
import { makeDitheredArt, ditherReveal } from '../lib/dither.js';
import { isZh, L, onLang } from '../i18n.js';

// The audit trail: every tool call, source and flag behind one answer.
const CARDS_EN = [
  { type: 'chat', title: 'SELLER: "500ml portable blender + spare Tritan cup, ¥38, 0.6 kg. Germany price for 25% margin?"', x: -720, y: -420, depth: 1.0 },
  { type: 'note', title: 'RULE: Below €150 (excl. VAT) EU duty is flat €3 per kind of item — no HS quiz needed before pricing', x: -340, y: -460, depth: 1.15 },
  { type: 'gold', title: 'classify_hs → 8509.40 (when needed for US duty or customs declaration) · confirmed by seller', x: 80, y: -380, depth: 0.9 },
  { type: 'specimen', title: 'WCO GRI 3(b) · goods put up in sets for retail sale', x: 520, y: -440, depth: 1.05 },
  { type: 'art', title: 'Fig. Waterfall · COGS → freight → €3 duty → returns 1/(1−r) → fee → VAT', x: 920, y: -360, depth: 0.85, seed: 3 },
  { type: 'gold', title: 'SOURCE: EU €3 per item tariff category · ec.europa.eu · 2026-11-08', x: -820, y: 20, depth: 1.1 },
  { type: 'art', title: 'Fig. 5,000-path margin distribution · LogNormal FX · Beta returns · P5 marked', x: -380, y: 60, depth: 0.95, seed: 4 },
  { type: 'chat', title: 'landed_cost(market="DE", item_categories=2) → deterministic · no LLM', x: 60, y: 40, depth: 1.2 },
  { type: 'art', title: 'Fig. Stress table · CNY +5% · returns +10 pp · freight +30%', x: 480, y: 80, depth: 1.0, seed: 5 },
  { type: 'note', title: 'FLAG: UN 3481 · IATA PI 967 · Li-ion packed in equipment (read in code by product_facts)', x: 900, y: 60, depth: 1.12 },
  { type: 'art', title: 'Fig. Localized listing · de-DE · facts only + placeholders', x: -700, y: 460, depth: 0.88, seed: 6 },
  { type: 'specimen', title: 'GUARDRAIL: check numbers, specs & cert claims against tool outputs + seller text', x: -260, y: 500, depth: 1.04 },
  { type: 'art', title: 'Fig. compare_eu · all 27 EU VAT rates ranked by profit per unit', x: 180, y: 460, depth: 0.92, seed: 7 },
  { type: 'gold', title: 'SOURCE: DE VAT 19% · IOSS · ECB daily reference FX', x: 600, y: 520, depth: 1.18 },
  { type: 'note', title: 'FLAG: food-contact material · EU Reg. 1935/2004 declaration needed', x: 980, y: 440, depth: 0.96 },
  { type: 'chat', title: 'compliance_flags(market="DE") → auto-run on every price · source URL per rule', x: -40, y: -180, depth: 1.08 }
];

// Same cards, same positions: only the words change. Tool and rule names stay as written in the code.
const TITLES_ZH = [
  '卖家：“500ml 便携榨汁杯 + Tritan 备用杯，成本 ¥38，0.6 kg，卖德国要 25% 毛利，定价多少？”',
  '规则：€150（不含增值税）以下欧盟统一关税按商品种类每类 €3 — 定价前无需追问 HS 编码',
  'classify_hs → 8509.40（美国计税或报关需要时调用）· 卖家确认',
  'WCO 归类总规则 3(b) · 零售成套货品',
  '图　售价构成 · 货值 → 运费 → €3 关税 → 退货 1/(1−r) → 佣金 → 增值税',
  '来源：欧盟每类商品 €3 关税 · ec.europa.eu · 2026-11-08',
  '图　5,000 次模拟毛利分布 · 对数正态汇率 · Beta 退货 · 标出 P5',
  'landed_cost(market="DE", item_categories=2) → 确定性计算 · 不经过 AI',
  '图　压力测试 · 人民币升值 5% · 退货上升 · 运费上涨 30%',
  '合规提示：UN 3481 · IATA PI 967 · 设备内装锂电池（由代码 product_facts 提取）',
  '图　本地化商品页 · 德语 · 仅写已确认事实 + 缺失参数留空位',
  '护栏：逐项核对数字、规格与认证声明，未命中数据源则自动重写',
  '图　compare_eu · 欧盟 27 国增值税与单件利润排序',
  '来源：德国增值税 19% · IOSS · 欧洲央行每日参考汇率',
  '合规提示：食品接触材料，需按欧盟 1935/2004 号法规出具声明',
  'compliance_flags(market="DE") → 每次定价自动运行 · 每条附法规出处'
];
const CARDS_DATA = CARDS_EN;
const cardTitle = (i) => (isZh() ? TITLES_ZH[i] : CARDS_EN[i].title);

const COLLABS = [
  { label: () => L('HS TOOL', 'HS 归类'), color: '#E8643C', phase: 0 },
  { label: () => L('COST ENGINE', '成本引擎'), color: '#2B3A8C', phase: 2.1 },
  { label: () => L('LISTING', '商品文案'), color: '#C9A24B', phase: 4.2 }
];
const cardMeta = (item, idx) =>
  item.type === 'art'
    ? `${L('STEP', '步骤')} ${String(idx + 1).padStart(2, '0')}`
    : (isZh() ? { chat: '工具调用', note: '合规提示', gold: '数据来源', specimen: '规则' } : { chat: 'TOOL CALL', note: 'FLAG', gold: 'PROVENANCE', specimen: 'RULE' })[item.type] || item.type.toUpperCase();

export function initCanvas(onFrame) {
  const viewport = document.getElementById('canvas-viewport');
  const world = document.getElementById('canvas-world');
  const gridBg = document.getElementById('canvas-grid-bg');
  const collabLayer = document.getElementById('canvas-collaborators');
  const minimapDot = document.getElementById('canvas-minimap-dot');
  const a11yList = document.getElementById('canvas-a11y-list');
  if (!viewport || !world) return;

  const minZoom = 0.6;
  const maxZoom = 1.4;
  const state = {
    panX: 0,
    panY: 0,
    zoom: 1,
    visible: false
  };

  const getTileSpan = () => {
    const vw = Math.max(window.innerWidth, 2560);
    const vh = Math.max(window.innerHeight, 1440);
    return {
      w: Math.ceil((vw * 1.3 + 480) / minZoom),
      h: Math.ceil((vh * 1.3 + 480) / minZoom)
    };
  };

  // Build 16 cards + accessible list
  const cardItems = CARDS_DATA.map((item, idx) => {
    const el = document.createElement('article');
    el.className = `canvas-card squircle ${
      item.type === 'note' ? 'canvas-card--note' : item.type === 'gold' ? 'canvas-card--gold' : ''
    }`;
    el.dataset.squircle = '24';

    if (item.type === 'art') {
      el.innerHTML = `
        <div class="canvas-card__meta">${cardMeta(item, idx)}</div>
        <canvas width="248" height="156" class="canvas-card__art"></canvas>
        <div class="figure-caption">${cardTitle(idx)}</div>
      `;
      const c = el.querySelector('canvas');
      if (c) makeDitheredArt(c, item.seed || idx, 'atelier', 2);
    } else {
      el.innerHTML = `
        <div class="canvas-card__meta">${cardMeta(item, idx)}</div>
        <div class="figure-caption">${cardTitle(idx)}</div>
      `;
    }

    world.appendChild(el);

    let li = null;
    if (a11yList) {
      li = document.createElement('li');
      li.textContent = cardTitle(idx);
      a11yList.appendChild(li);
    }

    return { ...item, el, li, revealed: false };
  });

  // Collaborator cursors
  const collabNodes = COLLABS.map((c) => {
    const node = document.createElement('div');
    node.className = 'collab-cursor';
    node.innerHTML = `
      <svg width="14" height="14" style="color:${c.color}"><use href="#sparkle"></use></svg>
      <div class="collab-cursor__tag">
        <span class="live-dot"></span>
        <span class="collab-cursor__name">${c.label()}</span>
      </div>
    `;
    collabLayer?.appendChild(node);
    return { ...c, node };
  });

  // Language switch: same cards in the same places, only the words change
  onLang({
    apply: () => {
      cardItems.forEach((item, idx) => {
        const meta = item.el.querySelector('.canvas-card__meta');
        const cap = item.el.querySelector('.figure-caption');
        if (meta) meta.textContent = cardMeta(item, idx);
        if (cap) cap.textContent = cardTitle(idx);
        if (item.li) item.li.textContent = cardTitle(idx);
      });
      collabNodes.forEach((c) => {
        const name = c.node.querySelector('.collab-cursor__name');
        if (name) name.textContent = c.label();
      });
    }
  });

  // Draggable proxy with inertia
  const proxy = document.createElement('div');
  const panXTo = gsap.quickTo(state, 'panX', { duration: 0.25, ease: 'power3.out' });
  const panYTo = gsap.quickTo(state, 'panY', { duration: 0.25, ease: 'power3.out' });
  const zoomTo = gsap.quickTo(state, 'zoom', { duration: 0.25, ease: 'power3.out' });

  Draggable.create(proxy, {
    trigger: viewport,
    type: 'x,y',
    inertia: true,
    onDrag() {
      panXTo(this.x);
      panYTo(this.y);
    },
    onThrowUpdate() {
      panXTo(this.x);
      panYTo(this.y);
    }
  });

  // Wheel handling: vertical passes through to page; horizontal pans; Ctrl/Cmd + wheel zooms
  viewport.addEventListener(
    'wheel',
    (e) => {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const nextZoom = gsap.utils.clamp(minZoom, maxZoom, state.zoom - e.deltaY * 0.0015);
        zoomTo(nextZoom);
      } else if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
        e.preventDefault();
        const nx = state.panX - e.deltaX;
        gsap.set(proxy, { x: nx });
        panXTo(nx);
      }
      // Vertical scroll intentionally passes through to page!
    },
    { passive: false }
  );

  // Keyboard navigation
  viewport.addEventListener('keydown', (e) => {
    const step = 80;
    if (e.key === 'ArrowLeft') panXTo(state.panX + step);
    else if (e.key === 'ArrowRight') panXTo(state.panX - step);
    else if (e.key === 'ArrowUp') panYTo(state.panY + step);
    else if (e.key === 'ArrowDown') panYTo(state.panY - step);
    else if (e.key === '+' || e.key === '=') zoomTo(Math.min(maxZoom, state.zoom + 0.12));
    else if (e.key === '-') zoomTo(Math.max(minZoom, state.zoom - 0.12));
    else if (e.key === '0') {
      panXTo(0);
      panYTo(0);
      zoomTo(1);
    }
  });

  const io = new IntersectionObserver((entries) => {
    state.visible = entries[0]?.isIntersecting ?? false;
  });
  io.observe(viewport);

  // The viewport's size, measured when it changes rather than read on every frame (a read after the
  // previous frame's style writes forced a layout).
  const rect = { width: viewport.clientWidth, height: viewport.clientHeight };
  new ResizeObserver(([entry]) => {
    rect.width = entry.contentRect.width;
    rect.height = entry.contentRect.height;
  }).observe(viewport);
  if (minimapDot) {
    minimapDot.style.left = '0px';
    minimapDot.style.top = '0px';
  }
  let lastZoom = null;
  let lastGrid = '';
  let lastDot = '';

  onFrame((time) => {
    if (!state.visible) return;
    const cx = rect.width / 2;
    const cy = rect.height / 2;
    const span = getTileSpan();

    // write only what changed: an unchanged background-position still re-paints the grid
    const zoom = state.zoom.toFixed(3);
    if (zoom !== lastZoom) {
      world.style.transform = `scale(${zoom})`;
      lastZoom = zoom;
    }
    if (gridBg) {
      const pos = `${(state.panX * 0.5).toFixed(1)}px ${(state.panY * 0.5).toFixed(1)}px`;
      if (pos !== lastGrid) {
        gridBg.style.backgroundPosition = pos;
        lastGrid = pos;
      }
    }

    cardItems.forEach((card) => {
      const wx = gsap.utils.wrap(-span.w / 2, span.w / 2, card.x + state.panX * card.depth);
      const wy = gsap.utils.wrap(-span.h / 2, span.h / 2, card.y + state.panY * card.depth);
      const sx = cx + wx - 140;
      const sy = cy + wy - 110;
      card.el.style.transform = `translate3d(${sx.toFixed(1)}px, ${sy.toFixed(1)}px, 0)`;

      if (!card.revealed && sx > -260 && sx < rect.width + 100 && sy > -220 && sy < rect.height + 100) {
        card.revealed = true;
        ditherReveal(card.el, { duration: 0.75 });
      }
    });

    collabNodes.forEach((c, i) => {
      const x = cx + Math.sin(time * 0.55 + c.phase) * (rect.width * 0.28);
      const y = cy + Math.cos(time * 0.42 + c.phase + i) * (rect.height * 0.25);
      c.node.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`;
    });

    if (minimapDot) {
      // transform, not left/top: moving it by left/top re-ran layout every frame
      const mx = gsap.utils.wrap(12, 104, 58 - state.panX * 0.03);
      const my = gsap.utils.wrap(12, 66, 39 - state.panY * 0.03);
      const dot = `translate(${mx.toFixed(1)}px, ${my.toFixed(1)}px) translate(-50%, -50%)`;
      if (dot !== lastDot) {
        minimapDot.style.transform = dot;
        lastDot = dot;
      }
    }
  });
}