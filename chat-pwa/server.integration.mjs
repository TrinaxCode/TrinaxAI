import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const appDir = fileURLToPath(new URL('.', import.meta.url));

function ensureFrontendFixture() {
  const distDir = path.join(appDir, 'dist');
  fs.mkdirSync(distDir, { recursive: true });
  const indexPath = path.join(distDir, 'index.html');
  try {
    const descriptor = fs.openSync(indexPath, 'wx');
    try {
      fs.writeFileSync(descriptor, '<!doctype html><title>test</title>\n');
    } finally {
      fs.closeSync(descriptor);
    }
  } catch (error) {
    if (error?.code !== 'EEXIST') throw error;
  }
}

function privateLanAddress() {
  for (const entries of Object.values(os.networkInterfaces())) {
    for (const entry of entries || []) {
      if (entry.family === 'IPv4' && !entry.internal && /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(entry.address)) {
        return entry.address;
      }
    }
  }
  return '';
}

function listen(server) {
  return new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => resolve(server.address().port));
  });
}

async function unusedPort() {
  const server = http.createServer();
  const port = await listen(server);
  await new Promise((resolve) => server.close(resolve));
  return port;
}

async function waitFor(predicate, timeoutMs = 3000) {
  const deadline = Date.now() + timeoutMs;
  while (!predicate()) {
    if (Date.now() >= deadline) throw new Error('timed out waiting for test state');
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
}

test('refuses insecure HTTP on a non-loopback host by default', async () => {
  ensureFrontendFixture();
  const gatewayPort = await unusedPort();
  const gateway = spawn(process.execPath, ['server.mjs'], {
    cwd: new URL('.', import.meta.url),
    env: {
      ...process.env,
      CI: 'true',
      TRINAXAI_PWA_HOST: '0.0.0.0',
      TRINAXAI_PWA_PORT: String(gatewayPort),
      TRINAXAI_ALLOW_INSECURE_HTTP: '0',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let stderr = '';
  gateway.stderr.on('data', (chunk) => { stderr += String(chunk); });
  const [code] = await once(gateway, 'exit');
  assert.notEqual(code, 0);
  assert.match(stderr, /refusing insecure HTTP/i);
});

test('network status reads CORS origins from disk instead of the stale service environment', async () => {
  ensureFrontendFixture();
  const gatewayPort = await unusedPort();
  const gateway = spawn(process.execPath, ['server.mjs'], {
    cwd: new URL('.', import.meta.url),
    env: {
      ...process.env,
      CI: 'true',
      TRINAXAI_PWA_HOST: '127.0.0.1',
      TRINAXAI_PWA_PORT: String(gatewayPort),
      // A refresh rewrites .env while the service keeps this outdated value.
      TRINAXAI_CORS_ORIGINS: 'https://stale.invalid:3334',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('gateway startup timed out')), 5000);
      gateway.once('exit', (code) => reject(new Error(`gateway exited with ${code}`)));
      gateway.stdout.on('data', (chunk) => {
        if (!String(chunk).includes('listening')) return;
        clearTimeout(timeout);
        resolve();
      });
    });

    const status = await (await fetch(`http://127.0.0.1:${gatewayPort}/api/network`)).json();
    let onDisk = '';
    try {
      const lines = fs.readFileSync(path.join(appDir, '..', '.env'), 'utf8').split('\n');
      onDisk = lines.filter((line) => line.startsWith('TRINAXAI_CORS_ORIGINS=')).pop()?.split('=', 2)[1].trim() || '';
    } catch { /* Without a .env the status falls back to the process environment. */ }
    assert.equal(
      status.configurationCurrent,
      status.urls.every((url) => (onDisk || 'https://stale.invalid:3334').includes(url)),
    );
    // This computer only: an out-of-date LAN configuration affects nobody, so it never asks for a refresh.
    assert.equal(status.lanAccess, false);
    assert.equal(status.needsRefresh, false);
  } finally {
    gateway.kill();
  }
});

test('a gateway open to the local network asks for a refresh when its LAN configuration is stale', async () => {
  ensureFrontendFixture();
  const gatewayPort = await unusedPort();
  const gateway = spawn(process.execPath, ['server.mjs'], {
    cwd: new URL('.', import.meta.url),
    env: {
      ...process.env,
      CI: 'true',
      TRINAXAI_PWA_HOST: '0.0.0.0',
      TRINAXAI_PWA_PORT: String(gatewayPort),
      TRINAXAI_ALLOW_INSECURE_HTTP: '1',
      TRINAXAI_CORS_ORIGINS: 'https://stale.invalid:3334',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('gateway startup timed out')), 5000);
      gateway.once('exit', (code) => reject(new Error(`gateway exited with ${code}`)));
      gateway.stdout.on('data', (chunk) => {
        if (!String(chunk).includes('listening')) return;
        clearTimeout(timeout);
        resolve();
      });
    });

    const status = await (await fetch(`http://127.0.0.1:${gatewayPort}/api/network`)).json();
    assert.equal(status.lanAccess, true);
    if (status.configurationCurrent === false) assert.equal(status.needsRefresh, true);
    assert.equal(status.needsRefresh, status.configurationCurrent === false || status.certificateCurrent === false);
  } finally {
    gateway.kill();
  }
});

test('production gateway preserves credentials, replaces proxy identity, and rejects missing assets', async () => {
  ensureFrontendFixture();
  let received;
  const backend = http.createServer((req, res) => {
    received = { path: req.url, headers: req.headers };
    res.writeHead(200, {
      'Content-Type': 'application/json',
      'Set-Cookie': 'trinaxai-device-token=backend-cookie; Path=/api; HttpOnly; SameSite=Strict',
    });
    res.end('{"ok":true}');
  });
  const backendPort = await listen(backend);
  const gatewayPort = await unusedPort();
  const gateway = spawn(process.execPath, ['server.mjs'], {
    cwd: new URL('.', import.meta.url),
    env: {
      ...process.env,
      CI: 'true',
      TRINAXAI_PWA_HOST: '127.0.0.1',
      TRINAXAI_PWA_PORT: String(gatewayPort),
      TRINAXAI_RAG_TARGET: `http://127.0.0.1:${backendPort}`,
      TRINAXAI_PROXY_SECRET: 'test-only-proxy-secret',
      TRINAXAI_ADMIN_TOKEN: 'test-admin-token',
      TRINAXAI_PWA_MAX_BODY_BYTES: '4',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('gateway startup timed out')), 5000);
      gateway.once('exit', (code) => reject(new Error(`gateway exited with ${code}`)));
      gateway.stdout.on('data', (chunk) => {
        if (!String(chunk).includes('listening')) return;
        clearTimeout(timeout);
        resolve();
      });
    });

    const response = await fetch(`http://127.0.0.1:${gatewayPort}/api/rag/private?value=1`, {
      headers: {
        'X-Admin-Token': 'test-admin-token',
        'X-TrinaxAI-Device-Token': 'device-credential',
        Cookie: 'trinaxai-device-token=cookie-credential',
        'X-TrinaxAI-Proxy': 'browser-spoof',
      },
    });
    assert.equal(response.status, 200);
    assert.equal(received.path, '/private?value=1');
    assert.equal(received.headers['x-trinaxai-device-token'], 'device-credential');
    assert.equal(received.headers.cookie, 'trinaxai-device-token=cookie-credential');
    assert.equal(received.headers['x-trinaxai-proxy'], 'v1');
    assert.notEqual(received.headers['x-trinaxai-proxy-signature'], undefined);
    assert.match(response.headers.get('set-cookie') || '', /HttpOnly/);
    assert.match(response.headers.get('set-cookie') || '', /Path=\/api/);

    const encodedPath = await fetch(`http://127.0.0.1:${gatewayPort}/api/rag/private%20file?value=1`, {
      headers: { 'X-Admin-Token': 'test-admin-token', 'X-TrinaxAI-Device-Token': 'device-credential' },
    });
    assert.equal(encodedPath.status, 200);
    const signedPath = '/private file';
    const payload = [
      'v1',
      '127.0.0.1',
      received.headers['x-trinaxai-proxy-timestamp'],
      received.headers['x-trinaxai-proxy-nonce'],
      'GET',
      signedPath,
    ].join('\n');
    const expectedSignature = createHmac('sha256', 'test-only-proxy-secret').update(payload, 'utf8').digest('hex');
    assert.equal(received.path, '/private%20file?value=1');
    assert.equal(received.headers['x-trinaxai-proxy-signature'], expectedSignature);

    const oversized = await fetch(`http://127.0.0.1:${gatewayPort}/api/rag/private`, {
      method: 'POST',
      headers: { 'X-Admin-Token': 'test-admin-token', 'Content-Type': 'text/plain' },
      body: '12345',
    });
    assert.equal(oversized.status, 413);
    assert.deepEqual((await oversized.json()).error, { code: 'proxy_body_too_large' });

    // fetch() cannot override Host, so send the rebinding request with http.get.
    const rebound = await new Promise((resolve, reject) => {
      http.get({ host: '127.0.0.1', port: gatewayPort, path: '/api/rag/app-state', headers: { Host: `evil.example:${gatewayPort}` } }, (res) => {
        let body = '';
        res.on('data', (chunk) => { body += chunk; });
        res.on('end', () => resolve({ status: res.statusCode, body }));
      }).on('error', reject);
    });
    assert.equal(rebound.status, 421);
    assert.deepEqual(JSON.parse(rebound.body).error, { code: 'untrusted_host' });
    assert.equal(received.path, '/private%20file?value=1');

    const missing = await fetch(`http://127.0.0.1:${gatewayPort}/assets/missing.js`);
    assert.equal(missing.status, 404);

    const network = await fetch(`http://127.0.0.1:${gatewayPort}/api/network`);
    assert.equal(network.status, 200);
    const networkBody = await network.json();
    assert.equal(networkBody.online, true);
    assert.equal(networkBody.capabilities.manageSystem, true);
    assert.equal(typeof networkBody.existingInstallation, 'boolean');
    assert.equal(networkBody.refreshCommand, 'trinaxai network refresh');
    // Without a private LAN interface (a container, an offline VM) the stable `.local` name is recommended.
    assert.match(
      networkBody.recommendedUrl,
      privateLanAddress() ? /^https:\/\/(?:\d{1,3}\.){3}\d{1,3}:/ : /^https:\/\/[^/]+\.local:\d+$/,
    );

    const forbiddenRefresh = await fetch(`http://127.0.0.1:${gatewayPort}/api/system/network-refresh`, {
      method: 'POST',
      headers: { Origin: 'https://example.com' },
    });
    assert.equal(forbiddenRefresh.status, 403);
  } finally {
    gateway.kill();
    await new Promise((resolve) => backend.close(resolve));
  }
});

test('production gateway returns a timeout when the upstream stalls', async () => {
  ensureFrontendFixture();
  const backend = http.createServer(() => {});
  const backendPort = await listen(backend);
  const gatewayPort = await unusedPort();
  const gateway = spawn(process.execPath, ['server.mjs'], {
    cwd: new URL('.', import.meta.url),
    env: {
      ...process.env,
      CI: 'true',
      TRINAXAI_PWA_HOST: '127.0.0.1',
      TRINAXAI_PWA_PORT: String(gatewayPort),
      TRINAXAI_RAG_TARGET: `http://127.0.0.1:${backendPort}`,
      TRINAXAI_ADMIN_TOKEN: 'test-admin-token',
      TRINAXAI_PWA_PROXY_TIMEOUT_MS: '100',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('gateway startup timed out')), 5000);
      gateway.once('exit', (code) => reject(new Error(`gateway exited with ${code}`)));
      gateway.stdout.on('data', (chunk) => {
        if (!String(chunk).includes('listening')) return;
        clearTimeout(timeout);
        resolve();
      });
    });
    const controller = new AbortController();
    const abortTimer = setTimeout(() => controller.abort(), 2000);
    const response = await fetch(`http://127.0.0.1:${gatewayPort}/api/rag/private`, {
      headers: { 'X-Admin-Token': 'test-admin-token' },
      signal: controller.signal,
    });
    clearTimeout(abortTimer);
    assert.equal(response.status, 504);
    assert.deepEqual((await response.json()).error, { code: 'proxy_timeout' });
  } finally {
    gateway.kill();
    await new Promise((resolve) => backend.close(resolve));
  }
});

test('production gateway rejects LAN host administration even with legacy credentials', async (t) => {
  const lanAddress = privateLanAddress();
  if (!lanAddress) return t.skip('no private LAN interface is available');
  ensureFrontendFixture();
  const gatewayPort = await unusedPort();
  const credentialsRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'trinaxai-legacy-device-'));
  const secret = 'ab'.repeat(32);
  const id = '0123456789abcdef01234567';
  const token = `txd_${id}_${'z'.repeat(43)}`;
  const tokenHash = createHmac('sha256', Buffer.from(secret, 'hex'))
    .update(`device-token\0${token}`)
    .digest('hex');
  const registryPath = path.join(credentialsRoot, 'registry.json');
  const secretPath = path.join(credentialsRoot, 'secret');
  fs.writeFileSync(registryPath, JSON.stringify({
    schema_version: 1,
    pairing_codes: {},
    devices: {
      [id]: { id, token_hash: tokenHash, scopes: ['system'], expires_at: null, revoked_at: null },
    },
  }));
  fs.writeFileSync(secretPath, secret);
  const gateway = spawn(process.execPath, ['server.mjs'], {
    cwd: new URL('.', import.meta.url),
    env: {
      ...process.env,
      CI: 'true',
      TRINAXAI_PWA_HOST: '0.0.0.0',
      TRINAXAI_PWA_PORT: String(gatewayPort),
      TRINAXAI_ALLOW_INSECURE_HTTP: '1',
      TRINAXAI_ADMIN_TOKEN: 'remote-admin',
      TRINAXAI_DEVICE_REGISTRY: registryPath,
      TRINAXAI_DEVICE_SECRET_FILE: secretPath,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('gateway startup timed out')), 5000);
      gateway.once('exit', (code) => reject(new Error(`gateway exited with ${code}`)));
      gateway.stdout.on('data', (chunk) => {
        if (!String(chunk).includes('listening')) return;
        clearTimeout(timeout);
        resolve();
      });
    });
    const base = `http://${lanAddress}:${gatewayPort}`;
    for (const headers of [
      { 'X-Admin-Token': 'remote-admin', Origin: `http://localhost:${gatewayPort}` },
      { 'X-TrinaxAI-Device-Token': token, Host: `localhost:${gatewayPort}` },
      { 'X-Forwarded-For': '127.0.0.1' },
    ]) {
      const system = await fetch(`${base}/api/system/stop-all`, { method: 'POST', headers });
      assert.equal(system.status, 403);
      const pull = await fetch(`${base}/api/ollama/api/pull`, {
        method: 'POST',
        headers: { ...headers, 'Content-Type': 'application/json' },
        body: '{"name":"example"}',
      });
      assert.equal(pull.status, 403);
      const remove = await fetch(`${base}/api/ollama/api/delete`, {
        method: 'DELETE',
        headers: { ...headers, 'Content-Type': 'application/json' },
        body: '{"name":"example"}',
      });
      assert.equal(remove.status, 403);
    }
    const chat = await fetch(`${base}/api/ollama/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{"model":"example","messages":[]}',
    });
    assert.equal(chat.status, 403);
    const network = await (await fetch(`${base}/api/network`)).json();
    assert.equal(network.capabilities.manageSystem, false);
    assert.equal('hostname' in network, false);
    assert.equal('addresses' in network, false);
    assert.equal('recommendedUrl' in network, false);
  } finally {
    gateway.kill();
    fs.rmSync(credentialsRoot, { recursive: true, force: true });
  }
});

test('production gateway lets only explicitly granted devices reach index, agent and modify routes', async (t) => {
  const lanAddress = privateLanAddress();
  if (!lanAddress) return t.skip('no private LAN interface is available');
  ensureFrontendFixture();
  const upstreamPaths = [];
  const backend = http.createServer((req, res) => {
    upstreamPaths.push(`${req.method} ${req.url}`);
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end('{"ok":true}');
  });
  const backendPort = await listen(backend);
  const gatewayPort = await unusedPort();
  const credentialsRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'trinaxai-granted-device-'));
  const secret = 'cd'.repeat(32);
  const hash = (token) => createHmac('sha256', Buffer.from(secret, 'hex')).update(`device-token\0${token}`).digest('hex');
  const device = (id, scopes, extra = {}) => {
    const token = `txd_${id}_${'q'.repeat(43)}`;
    return { token, record: { id, token_hash: hash(token), scopes, expires_at: null, revoked_at: null, ...extra } };
  };
  const granted = device('aaaaaaaaaaaaaaaaaaaaaaaa', ['chat', 'index', 'agent', 'modify'], { grants_version: 2 });
  const agentOnly = device('bbbbbbbbbbbbbbbbbbbbbbbb', ['chat', 'agent'], { grants_version: 2 });
  const legacy = device('cccccccccccccccccccccccc', ['chat', 'index', 'agent', 'modify']);
  const forged = device('dddddddddddddddddddddddd', ['chat', 'system', 'agent_yolo'], { grants_version: 2 });
  const registryPath = path.join(credentialsRoot, 'registry.json');
  const secretPath = path.join(credentialsRoot, 'secret');
  fs.writeFileSync(registryPath, JSON.stringify({
    schema_version: 1,
    pairing_codes: {},
    devices: Object.fromEntries([granted, agentOnly, legacy, forged].map((item) => [item.record.id, item.record])),
  }));
  fs.writeFileSync(secretPath, secret);
  const gateway = spawn(process.execPath, ['server.mjs'], {
    cwd: new URL('.', import.meta.url),
    env: {
      ...process.env,
      CI: 'true',
      TRINAXAI_PWA_HOST: '0.0.0.0',
      TRINAXAI_PWA_PORT: String(gatewayPort),
      TRINAXAI_ALLOW_INSECURE_HTTP: '1',
      TRINAXAI_ADMIN_TOKEN: 'remote-admin',
      TRINAXAI_PROXY_SECRET: 'integration-proxy-secret',
      TRINAXAI_RAG_TARGET: `http://127.0.0.1:${backendPort}`,
      TRINAXAI_DEVICE_REGISTRY: registryPath,
      TRINAXAI_DEVICE_SECRET_FILE: secretPath,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('gateway startup timed out')), 5000);
      gateway.once('exit', (code) => reject(new Error(`gateway exited with ${code}`)));
      gateway.stdout.on('data', (chunk) => {
        if (!String(chunk).includes('listening')) return;
        clearTimeout(timeout);
        resolve();
      });
    });
    const base = `http://${lanAddress}:${gatewayPort}`;
    const call = (item, method, route, extra = {}) => fetch(`${base}${route}`, {
      method,
      headers: { ...(item ? { 'X-TrinaxAI-Device-Token': item.token } : {}), ...extra },
    }).then((response) => response.status);

    // Each granted scope reaches only its own area.
    assert.equal(await call(granted, 'POST', '/api/rag/v1/agent'), 200);
    assert.equal(await call(granted, 'POST', '/api/rag/system/index-upload'), 200);
    assert.equal(await call(granted, 'POST', '/api/rag/v1/memory'), 200);
    assert.equal(await call(agentOnly, 'POST', '/api/rag/v1/agent'), 200);
    assert.equal(await call(agentOnly, 'POST', '/api/rag/system/index-upload'), 403);
    assert.equal(await call(agentOnly, 'POST', '/api/rag/v1/memory'), 403);

    // Nothing makes host-only operations reachable remotely.
    for (const route of ['/api/rag/system/shutdown', '/api/rag/v1/pairing/devices']) {
      assert.equal(await call(granted, 'POST', route), 403);
      assert.equal(await call(forged, 'POST', route), 403);
      assert.equal(await call(null, 'POST', route, { 'X-Admin-Token': 'remote-admin' }), 403);
    }
    assert.equal(await call(granted, 'PATCH', `/api/rag/v1/pairing/devices/${granted.record.id}`), 403);

    // Records from before per-device grants, forged host-only scopes and a bare
    // remote admin token never unlock elevated routes.
    assert.equal(await call(legacy, 'POST', '/api/rag/v1/agent'), 403);
    assert.equal(await call(legacy, 'POST', '/api/rag/system/index-upload'), 403);
    assert.equal(await call(forged, 'POST', '/api/rag/v1/agent'), 403);
    assert.equal(await call(null, 'POST', '/api/rag/v1/agent', { 'X-Admin-Token': 'remote-admin' }), 403);
    assert.equal(await call(null, 'POST', '/api/rag/v1/agent'), 403);

    assert.ok(upstreamPaths.every((entry) => !entry.includes('shutdown') && !entry.includes('pairing')));
  } finally {
    gateway.kill();
    backend.close();
    fs.rmSync(credentialsRoot, { recursive: true, force: true });
  }
});

test('production gateway releases abandoned inference streams and keeps tags responsive', async () => {
  ensureFrontendFixture();
  let chatRequests = 0;
  let firstChatClosed = false;
  const backend = http.createServer((req, res) => {
    if (req.url === '/api/tags') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end('{"models":[]}');
      return;
    }
    if (req.url !== '/api/chat') {
      res.writeHead(404);
      res.end();
      return;
    }
    chatRequests += 1;
    if (chatRequests === 1) {
      req.once('close', () => { firstChatClosed = true; });
      res.writeHead(200, { 'Content-Type': 'application/x-ndjson' });
      res.write('{"message":{"content":"partial"}}\n');
      return;
    }
    res.writeHead(200, { 'Content-Type': 'application/x-ndjson' });
    res.end('{"message":{"content":"complete"}}\n');
  });
  const backendPort = await listen(backend);
  const gatewayPort = await unusedPort();
  const lockRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'trinaxai-gateway-'));
  const lockPath = path.join(lockRoot, 'inference.lock');
  const gateway = spawn(process.execPath, ['server.mjs'], {
    cwd: new URL('.', import.meta.url),
    env: {
      ...process.env,
      CI: 'true',
      TRINAXAI_PWA_HOST: '127.0.0.1',
      TRINAXAI_PWA_PORT: String(gatewayPort),
      TRINAXAI_OLLAMA_TARGET: `http://127.0.0.1:${backendPort}`,
      TRINAXAI_INFERENCE_LOCK_FILE: lockPath,
      TRINAXAI_INFERENCE_QUEUE_TIMEOUT: '2',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('gateway startup timed out')), 5000);
      gateway.once('exit', (code) => reject(new Error(`gateway exited with ${code}`)));
      gateway.stdout.on('data', (chunk) => {
        if (!String(chunk).includes('listening')) return;
        clearTimeout(timeout);
        resolve();
      });
    });

    const controller = new AbortController();
    const firstResponse = await fetch(`http://127.0.0.1:${gatewayPort}/api/ollama/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{"model":"test","messages":[],"stream":true}',
      signal: controller.signal,
    });
    assert.equal(firstResponse.status, 200);
    await waitFor(() => chatRequests === 1);
    assert.equal((await fetch(`http://127.0.0.1:${gatewayPort}/api/ollama/api/tags`)).status, 200);

    controller.abort();
    await firstResponse.body?.cancel().catch(() => undefined);
    await waitFor(() => firstChatClosed);
    await waitFor(() => !fs.existsSync(lockPath));

    const secondResponse = await fetch(`http://127.0.0.1:${gatewayPort}/api/ollama/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{"model":"test","messages":[],"stream":true}',
    });
    assert.equal(secondResponse.status, 200);
    assert.match(await secondResponse.text(), /complete/);
  } finally {
    gateway.kill();
    await new Promise((resolve) => backend.close(resolve));
    fs.rmSync(lockRoot, { recursive: true, force: true });
  }
});

test('production gateway enforces CSRF checks and strips cookies on /api/ollama/*, and recovers from an empty proxy secret', async () => {
  ensureFrontendFixture();
  let lastOllamaHeaders = null;
  let lastRagHeaders = null;
  const ollamaBackend = http.createServer((req, res) => {
    lastOllamaHeaders = req.headers;
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end('{"models":[]}');
  });
  const ragBackend = http.createServer((req, res) => {
    lastRagHeaders = req.headers;
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end('{"ok":true}');
  });
  const ollamaPort = await listen(ollamaBackend);
  const ragPort = await listen(ragBackend);
  const gatewayPort = await unusedPort();
  const secretRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'trinaxai-secret-race-'));
  const secretPath = path.join(secretRoot, '.proxy_secret');
  const deviceSecret = 'ef'.repeat(32);
  const deviceId = '111111111111111111111111';
  const deviceToken = `txd_${deviceId}_${'m'.repeat(43)}`;
  const deviceHash = createHmac('sha256', Buffer.from(deviceSecret, 'hex'))
    .update(`device-token\0${deviceToken}`)
    .digest('hex');
  const registryPath = path.join(secretRoot, 'device_pairing.json');
  const deviceSecretPath = path.join(secretRoot, '.device_secret');
  fs.writeFileSync(registryPath, JSON.stringify({
    schema_version: 1,
    pairing_codes: {},
    devices: {
      [deviceId]: { id: deviceId, token_hash: deviceHash, scopes: ['chat'], expires_at: null, revoked_at: null },
    },
  }));
  fs.writeFileSync(deviceSecretPath, deviceSecret);
  // Start with an empty secret file to simulate a startup race.
  fs.writeFileSync(secretPath, '', { mode: 0o600 });
  const env = {
    ...process.env,
    CI: 'true',
    TRINAXAI_PWA_HOST: '127.0.0.1',
    TRINAXAI_PWA_PORT: String(gatewayPort),
    TRINAXAI_OLLAMA_TARGET: `http://127.0.0.1:${ollamaPort}`,
    TRINAXAI_RAG_TARGET: `http://127.0.0.1:${ragPort}`,
    TRINAXAI_PROXY_SECRET_FILE: secretPath,
    TRINAXAI_DEVICE_REGISTRY: registryPath,
    TRINAXAI_DEVICE_SECRET_FILE: deviceSecretPath,
  };
  delete env.TRINAXAI_PROXY_SECRET;
  const gateway = spawn(process.execPath, ['server.mjs'], {
    cwd: new URL('.', import.meta.url),
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('gateway startup timed out')), 5000);
      gateway.once('exit', (code) => reject(new Error(`gateway exited with ${code}`)));
      gateway.stdout.on('data', (chunk) => {
        if (!String(chunk).includes('listening')) return;
        clearTimeout(timeout);
        resolve();
      });
    });

    // Cross-site Origin and Sec-Fetch-Site: cross-site are rejected on /api/ollama/*.
    const evilOrigin = await fetch(`http://127.0.0.1:${gatewayPort}/api/ollama/api/generate`, {
      method: 'POST',
      headers: { Origin: 'https://evil.example', 'Content-Type': 'text/plain' },
      body: '{"model":"test"}',
    });
    assert.equal(evilOrigin.status, 403);
    assert.deepEqual((await evilOrigin.json()).error, { code: 'proxy_origin_rejected' });
    assert.equal(lastOllamaHeaders, null);

    const crossSiteFetch = await fetch(`http://127.0.0.1:${gatewayPort}/api/ollama/api/tags`, {
      headers: { 'Sec-Fetch-Site': 'cross-site' },
    });
    assert.equal(crossSiteFetch.status, 403);
    assert.deepEqual((await crossSiteFetch.json()).error, { code: 'proxy_origin_rejected' });
    assert.equal(lastOllamaHeaders, null);

    // Same-origin requests with a valid device cookie succeed and never leak Cookie to Ollama.
    const sameOrigin = await fetch(`http://127.0.0.1:${gatewayPort}/api/ollama/api/tags`, {
      headers: {
        Origin: `http://127.0.0.1:${gatewayPort}`,
        'Sec-Fetch-Site': 'same-origin',
        Cookie: `trinaxai-device-token=${deviceToken}; theme=dark`,
      },
    });
    assert.equal(sameOrigin.status, 200);
    assert.equal(lastOllamaHeaders.cookie, undefined);

    // First RAG request sees empty secret (unsigned), then writing the secret
    // heals subsequent requests without restarting the gateway.
    const unsignedRag = await fetch(`http://127.0.0.1:${gatewayPort}/api/rag/health`);
    assert.equal(unsignedRag.status, 200);
    assert.equal(lastRagHeaders['x-trinaxai-proxy-signature'], undefined);

    fs.writeFileSync(secretPath, 'healed-proxy-secret-value', { mode: 0o600 });
    const signedRag = await fetch(`http://127.0.0.1:${gatewayPort}/api/rag/health`);
    assert.equal(signedRag.status, 200);
    assert.equal(lastRagHeaders['x-trinaxai-proxy'], 'v1');
    assert.ok(lastRagHeaders['x-trinaxai-proxy-signature']);
  } finally {
    gateway.kill();
    await new Promise((resolve) => ollamaBackend.close(resolve));
    await new Promise((resolve) => ragBackend.close(resolve));
    fs.rmSync(secretRoot, { recursive: true, force: true });
  }
});
