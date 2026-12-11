// SPDX-FileCopyrightText: 2026 irot
// SPDX-License-Identifier: Apache-2.0
// Just enough of a DOM to mount the door page in Node: elements, text nodes, attributes, listeners.
// Like the real DOM, append() turns anything that is not a node into text (append(null) writes "null").
class TextNode {
  constructor(data) { this.nodeType = 3; this.data = String(data); }
  get textContent() { return this.data; }
}

class El {
  constructor(tag, doc) {
    this.nodeType = 1; this.tagName = tag; this.attrs = {}; this.children = []; this.listeners = {}; this.value = ""; this.doc = doc;
    doc.created.push(tag);
  }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "value") this.value = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  append(...kids) { for (const k of kids) this.children.push(k && k.nodeType ? k : new TextNode(k)); }
  replaceChildren(...kids) { this.children = []; this.append(...kids); }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  fire(type) { for (const fn of this.listeners[type] || []) fn({ target: this }); }
  get textContent() { return this.children.map((c) => c.textContent).join(""); }
  all(pred, out = []) { for (const c of this.children) if (c.nodeType === 1) { if (pred(c)) out.push(c); c.all(pred, out); } return out; }
}

class FakeDocument {
  constructor() { this.created = []; this.documentElement = new El("html", this); }
  createElement(tag) { return new El(tag, this); }
  createElementNS(ns, tag) { return new El(tag, this); }
  createTextNode(text) { return new TextNode(text); }
}

module.exports = { FakeDocument };
