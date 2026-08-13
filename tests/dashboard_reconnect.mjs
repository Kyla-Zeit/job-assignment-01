import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const elements = {
  '#grid': { innerHTML: '' },
  '#empty': { classList: { toggle() {} } },
  '#connection-status': { textContent: '', className: '' },
  '#error': { textContent: '', classList: { toggle() {} } },
};

globalThis.document = {
  querySelector(selector) {
    return elements[selector];
  },
};

const windowListeners = new Map();
let retry;
globalThis.window = {
  location: { protocol: 'http:', host: 'localhost:3000' },
  addEventListener(type, callback) {
    windowListeners.set(type, callback);
  },
  setTimeout(callback) {
    retry = callback;
    return 1;
  },
  clearTimeout() {},
};

const sockets = [];
class FakeWebSocket {
  static OPEN = 1;

  constructor() {
    this.readyState = 0;
    this.listeners = new Map();
    sockets.push(this);
  }

  addEventListener(type, callback) {
    const callbacks = this.listeners.get(type) ?? [];
    callbacks.push(callback);
    this.listeners.set(type, callbacks);
  }

  async emit(type, event = {}) {
    if (type === 'open') this.readyState = FakeWebSocket.OPEN;
    if (type === 'close') this.readyState = 3;
    for (const callback of this.listeners.get(type) ?? []) {
      await callback(event);
    }
  }

  close() {
    this.readyState = 3;
  }
}
globalThis.WebSocket = FakeWebSocket;

const fetches = [];
globalThis.fetch = () =>
  new Promise((resolve) => {
    fetches.push(resolve);
  });

function reading(generation, sequence, value) {
  return {
    deviceId: 'device-01',
    metric: 'temperature',
    bootId: `boot-${generation}`,
    generation,
    sequence,
    deviceTime: '2026-08-12T09:00:00Z',
    receivedAt: '2026-08-12T09:00:01Z',
    value,
  };
}

function resolveSnapshot(index, devices) {
  fetches[index]({ ok: true, json: async () => ({ devices }) });
}

async function settle() {
  await new Promise((resolve) => setTimeout(resolve, 0));
}

await import(pathToFileURL('telemetry_gateway/static/app.js'));
assert.equal(fetches.length, 1, 'startup fetches a snapshot');
resolveSnapshot(0, [reading(1, 1, 21)]);
await settle();
assert.equal(sockets.length, 1);

const first = sockets[0];
const opening = first.emit('open');
assert.equal(fetches.length, 2, 'opening the socket fetches another snapshot');
await first.emit('message', {
  data: JSON.stringify({
    type: 'device.state.changed',
    data: reading(1, 3, 23),
  }),
});
resolveSnapshot(1, [reading(1, 2, 22)]);
await opening;
assert.match(elements['#grid'].innerHTML, /23\.00/);
assert.match(elements['#grid'].innerHTML, /<dd>3<\/dd>/);

await first.emit('close');
assert.equal(typeof retry, 'function');
retry();
assert.equal(sockets.length, 2);
const second = sockets[1];
const reconnecting = second.emit('open');
assert.equal(fetches.length, 3, 'reconnection fetches authoritative state');
resolveSnapshot(2, [reading(2, 1, 30)]);
await reconnecting;
assert.match(elements['#grid'].innerHTML, /30\.00/);
assert.match(elements['#grid'].innerHTML, /Generation<\/dt><dd>2<\/dd>/);

windowListeners.get('beforeunload')();
