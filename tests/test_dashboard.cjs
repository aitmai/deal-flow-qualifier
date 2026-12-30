const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

function dashboard() {
  const elements = new Map();
  function element() {
    return {
      children: [], style: {}, textContent: '',
      set innerHTML(value) { this.html = value; this.children = []; },
      get innerHTML() { return this.html || ''; },
      appendChild(child) { this.children.push(child); },
    };
  }
  const document = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, element());
      return elements.get(id);
    },
    createElement: element,
  };
  const html = fs.readFileSync(path.join(__dirname, '../templates/dashboard.html'), 'utf8');
  const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  const context = vm.createContext({document});
  vm.runInContext(script, context);
  return {context, get: id => document.getElementById(id)};
}

const partial = {
  company: 'Example', scores: {team: 8}, verdict: 'NEEDS_REVIEW',
  total_score: null, review_reason: '1 of 7 criteria scored. risk unresolved.',
};

test('review displays valid scores and reason with a pending total', () => {
  const {context, get} = dashboard();
  context.renderResults([partial]);
  const html = get('results-body').children[0].innerHTML;
  assert.match(html, /Needs review/);
  assert.match(html, /Pending/);
  assert.match(html, />8<\/td>/);
  assert.match(html, /risk unresolved/);
  assert.doesNotMatch(html, /0\/100|null\/100|NaN/);
  assert.equal(get('ct-review').textContent, 1);
  assert.equal(get('ct-no').textContent, 0);
});

test('review and service failures do not inflate rejection counts', () => {
  const {context, get} = dashboard();
  context.renderResults([
    partial, {verdict: 'ERROR', total_score: null},
    {verdict: 'NO', total_score: 30}, {verdict: 'PASS', total_score: 80},
    {verdict: 'WATCH', total_score: 60},
  ]);
  for (const key of ['review', 'no', 'pass', 'watch']) {
    assert.equal(get('ct-' + key).textContent, 1);
  }
  context.renderResults([{verdict: 'PASS', total_score: 80}]);
  assert.equal(get('results-body').children.length, 1);
  assert.equal(get('ct-review').textContent, 0);
});

test('model text and retry diagnostics are displayed as text', () => {
  const {context, get} = dashboard();
  const attack = '<img src=x onerror="alert(1)">';
  context.renderResults([{...partial, company: attack, review_reason: attack, concerns: attack}]);
  const html = get('results-body').children[0].innerHTML;
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /&lt;img/);
  context.addLog('12:00', attack);
  assert.doesNotMatch(get('log').children[0].innerHTML, /<img/);
});
