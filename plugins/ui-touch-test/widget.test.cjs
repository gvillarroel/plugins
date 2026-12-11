const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");

const html = readFileSync(join(__dirname, "widget.html"), "utf8");
const script = html.match(/<script id="interaction">([\s\S]+?)<\/script>/)[1];
const origin = "https://host.example";

function mount({ reducedMotion = false, observe = true } = {}) {
  const messages = [];
  const window = new EventTarget();
  window.parent = { postMessage(data, target) { messages.push({ data, target }); } };
  const nodes = Object.fromEntries(["pad", "reset", "value", "unit", "target"]
    .map(name => [name, new EventTarget()]));
  const root = {
    dataset: {}, height: 240,
    querySelector: selector => nodes[selector.slice(1)],
    getBoundingClientRect() { return { height: this.height }; },
  };
  nodes.pad.focus = () => { root.focused = true; };
  nodes.target.animate = () => {
    root.animated = true;
    return { cancel() { root.animated = false; } };
  };
  const context = { window, document: { getElementById: () => root }, AbortController,
    matchMedia: () => ({ matches: reducedMotion }) };
  if (observe) context.ResizeObserver = class {
    constructor(callback) { root.resize = callback; }
    observe(element) { assert.equal(element, root); }
    disconnect() { root.disconnected = true; }
  };
  runInNewContext(script, context);
  function receive(payload, source = window.parent, from = origin) {
    window.dispatchEvent(Object.assign(new Event("message"), {
      data: { jsonrpc: "2.0", ...payload }, source, origin: from,
    }));
  }
  return { window, root, messages, nodes, receive, tap: () => nodes.pad.dispatchEvent(new Event("click")) };
}

const handshake = { id: 1, result: { protocolVersion: "2026-01-26", hostContext: { theme: "dark" } } };

test("cards count independently, respect reduced motion and never send touch totals", () => {
  const a = mount(), b = mount({ reducedMotion: true });
  a.receive(handshake);
  const before = a.messages.length;
  a.tap();
  a.tap();
  b.tap();
  assert.equal(a.nodes.value.textContent, "2");
  assert.equal(a.nodes.unit.textContent, "toques");
  assert.equal(b.nodes.unit.textContent, "toque");
  assert.equal(b.root.animated, undefined);
  assert.equal(a.nodes.reset.disabled, false);
  a.nodes.reset.dispatchEvent(new Event("click"));
  assert.equal(a.nodes.value.textContent, "0");
  assert.equal(a.nodes.reset.disabled, true);
  assert.equal(a.root.focused, true);
  assert.equal(a.root.animated, false);
  assert.equal(a.messages.length, before);
});

test("only the initialized host controls the card, teardown releases pending work", () => {
  const { root, messages, nodes, receive, tap } = mount();
  receive(handshake, {});
  assert.equal(messages.length, 1);
  receive(handshake);
  assert.equal(root.dataset.theme, "dark");
  assert.equal(messages.at(-1).data.params.height, 240);
  root.resize();
  assert.equal(messages.length, 3);
  const close = { id: 7, method: "ui/resource-teardown" };
  receive(close, undefined, "https://other.example");
  tap();
  assert.equal(root.animated, true);
  receive(close);
  assert.equal(root.disconnected, true);
  assert.equal(root.animated, false);
  assert.equal(messages.at(-1).data.id, 7);
  assert.equal(messages.at(-1).target, origin);
  root.height = 400;
  root.resize();
  tap();
  receive(close);
  assert.equal(nodes.value.textContent, "1");
  assert.equal(messages.length, 4);
});

test("resize fallback works without ResizeObserver and detaches on close", () => {
  const { window, root, messages, receive } = mount({ observe: false });
  receive(handshake);
  root.height = 199.3;
  window.dispatchEvent(new Event("resize"));
  assert.equal(messages.at(-1).data.params.height, 200);
  receive({ id: 8, method: "ui/resource-teardown" });
  root.height = 300;
  window.dispatchEvent(new Event("resize"));
  assert.equal(messages.at(-1).data.id, 8);
});
