import test from 'node:test';
import assert from 'node:assert/strict';

import { esc, inline, renderMarkdown } from '../../src/lib/markdown.js';

test('esc escapes all HTML meta-characters', () => {
  assert.equal(esc(`<script>alert("x"&'y')</script>`), '&lt;script&gt;alert(&quot;x&quot;&amp;&#39;y&#39;)&lt;/script&gt;');
});

test('renderMarkdown neutralises XSS and javascript: links', () => {
  const out = renderMarkdown('Click [me](javascript:alert(1)) and <img src=x onerror=alert(1)>');
  assert.ok(!out.includes('<img'));
  assert.ok(!out.includes('href="javascript:'));
  assert.ok(out.includes('&lt;img'));
});

test('renderMarkdown renders headings, links, lists, inline code, and tables', () => {
  const md = [
    '## Summary',
    '',
    'Charge **€26.54** using `landed_cost` ([source](https://ec.europa.eu/test)).',
    '',
    '- Item one',
    '- Item two',
    '',
    '| Key | Value |',
    '|---|---|',
    '| Price | €26.54 |'
  ].join('\n');
  const html = renderMarkdown(md);
  assert.ok(html.includes('<h4>Summary</h4>'));
  assert.ok(html.includes('<strong>€26.54</strong>'));
  assert.ok(html.includes('<code>landed_cost</code>'));
  assert.ok(html.includes('href="https://ec.europa.eu/test"'));
  assert.ok(html.includes('<ul><li>Item one</li><li>Item two</li></ul>'));
  assert.ok(html.includes('<table><thead><tr><th>Key</th><th>Value</th></tr></thead><tbody><tr><td>Price</td><td>€26.54</td></tr></tbody></table>'));
});

test('inline only links http/https URLs', () => {
  assert.ok(inline('[ok](https://example.com)').includes('<a href="https://example.com"'));
  assert.ok(!inline('[bad](data:text/html,hi)').includes('<a '));
});
