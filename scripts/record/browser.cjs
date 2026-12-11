'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.RECORD_PLAYWRIGHT);

const env = process.env;
const lang = env.RECORD_LANG;
const local = (en, es) => lang === 'es' ? es : en;
const dimensions = { width: 1280, height: 720 };
const pause = (page, ms = 900) => page.waitForTimeout(ms);
const byButton = (page, name) => page.getByRole('button', { name, exact: true });
const timeout = env.RECORD_CLIP === 'agent-web' || env.RECORD_CLIP === 'voice-call' ? 140_000 : 95_000;

function note(text) {
  fs.appendFileSync(path.join(env.RECORD_SCRATCH, 'web-result.txt'), `${text}\n`);
}

class Skip extends Error {}

async function contextFor(browser, record) {
  const context = await browser.newContext({
    viewport: dimensions,
    locale: lang === 'es' ? 'es-ES' : 'en-US',
    serviceWorkers: 'block',
    permissions: env.RECORD_MIC ? ['microphone'] : [],
    ...(record && { recordVideo: { dir: env.RECORD_SCRATCH, size: dimensions } }),
  });
  // Do not fetch external images, links, scripts, or analytics from a demo page.
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    return url.origin === env.RECORD_URL ? route.continue() : route.abort();
  });
  await context.addInitScript(({ lang, workspace, model, clip }) => {
    const defaults = {
      'tc-onboarding-complete': 'true',
      'tc-lang': lang,
      'tc-theme': 'dark',
      'tc-thinking-mode': '0',
      'tc-auto-download-models': '0',
      'tc-agent-workspace': workspace,
      'tc-models-chat': model,
      'tc-models-code': model,
      'tc-models-fast': model,
      'tc-models-deep': model,
      'tc-models-embed': 'qwen3-embedding:0.6b',
    };
    for (const [key, value] of Object.entries(defaults)) localStorage.setItem(key, value);
    if (clip === 'voice-call') {
      // Headless Chromium does not provide reliable Web Speech recognition;
      // let the product select its actual local STT fallback. An empty voice
      // list also sends the spoken reply through the local TTS backend.
      const synthesis = {
        getVoices: () => [],
        speak() {},
        cancel() {},
        pause() {},
        resume() {},
        addEventListener() {},
        removeEventListener() {},
        pending: false,
        speaking: false,
        paused: false,
      };
      Object.defineProperty(window, 'speechSynthesis', { configurable: true, get: () => synthesis });
      Object.defineProperties(window, {
        SpeechRecognition: { value: undefined },
        webkitSpeechRecognition: { value: undefined },
      });
    }
  }, { lang, workspace: env.RECORD_WORKSPACE, model: env.RECORD_MODEL, clip: env.RECORD_CLIP });
  return context;
}

async function open(page, route = '') {
  await page.goto(`${env.RECORD_URL}/${route}`, { waitUntil: 'domcontentloaded' });
}

async function indexFolder(page, visible) {
  await open(page, '#/settings/indexing');
  const select = byButton(page, local('Choose folder & index', 'Elegir carpeta e indexar'));
  await select.waitFor();
  if (visible) await pause(page);
  const chooser = page.waitForEvent('filechooser');
  await select.click();
  await (await chooser).setFiles(env.RECORD_WORKSPACE);
  if (visible) await pause(page);
  await byButton(page, local('Index now', 'Indexar ahora')).click();
  await page.getByText(local('Indexing complete', 'Indexación terminada'), { exact: true })
    .waitFor({ timeout });
  if (await page.getByText(/Some files were not indexed|Algunos archivos no se indexaron/).isVisible()) {
    throw new Error('The seeded folder was only partially indexed');
  }
}

async function send(page, input) {
  await input.fill(env.RECORD_PROMPT);
  await pause(page);
  await byButton(page, local('Send', 'Enviar')).click();
}

async function sendText(page, text) {
  const input = page.locator('textarea').last();
  await input.fill(text);
  await pause(page);
  await byButton(page, local('Send', 'Enviar')).click();
}

async function chat(page) {
  await open(page);
  await byButton(page, 'RAG').click();
  await send(page, page.locator('[data-composer-root] textarea'));
  const sources = page.locator('.tc-sources-card button[aria-controls]').last();
  await sources.waitFor({ timeout });
  await pause(page);
  if (await sources.getAttribute('aria-expanded') !== 'true') await sources.click();
  await page.locator('.tc-sources-card').getByText('field-guide.md', { exact: true }).waitFor();
}

async function pair(page) {
  await open(page, '#/settings/advanced');
  await pause(page);
  await byButton(page, local('Generate code for another device', 'Generar código para otro dispositivo')).click();
  await page.getByRole('heading', { name: local('Code ready to share', 'Código listo para compartir') }).waitFor();
}

async function approve(page, check) {
  const allow = byButton(page, local('Allow', 'Permitir'));
  await allow.waitFor({ timeout });
  const value = (await allow.locator('../../..').locator('pre').first().innerText()).trim();
  const scope = allow.locator('../../../..');
  if (!await check(scope, value)) throw new Error(`Unexpected tool request; not approved: ${value}`);
  await pause(page, 1800);
  await allow.click();
  await allow.waitFor({ state: 'hidden', timeout });
  return value;
}

async function approveFetch(page, pattern) {
  await approve(page, async (scope, value) => pattern.test(value)
    && await scope.getByText('web_fetch', { exact: true }).isVisible());
  await page.locator('pre').filter({ hasText: /Fetched:/ }).first().waitFor({ timeout });
}

async function settleSearch(page) {
  const deadline = Date.now() + timeout;
  const allowName = local('Allow', 'Permitir');
  while (Date.now() < deadline) {
    const allow = byButton(page, allowName);
    if (await allow.isVisible() && await allow.locator('../../../..').getByText('web_fetch', { exact: true }).isVisible()) {
      const preview = (await allow.locator('../../..').locator('pre').first().innerText()).trim();
      if (!/^https?:\/\//i.test(preview)) throw new Error(`Unexpected fetch request: ${preview}`);
      await pause(page, 1200);
      await allow.click();
      await allow.waitFor({ state: 'hidden', timeout });
      await page.locator('pre').filter({ hasText: /Fetched:/ }).first().waitFor({ timeout });
      return 'fetched';
    }
    if (await page.locator('pre').filter({ hasText: /https?:\/\/(?:docs\.)?python\.org|uddg=https/i }).count()) {
      return 'results';
    }
    if (await page.getByText(/tool_status=degraded|temporarily blocked|DuckDuckGo/i).count()) return 'blocked';
    await page.waitForTimeout(500);
  }
  return 'timeout';
}

async function agent(page, web) {
  await open(page, '#/agent');
  if (web) {
    const toggle = page.getByRole('button', { name: /Web search (on|off)|Búsqueda web (activada|desactivada)/i });
    await page.locator('textarea').waitFor();
    if (!await toggle.isVisible()) throw new Skip('Agent web control is not available in this checkout.');
    if (/off|desactivada/i.test(await toggle.getAttribute('aria-label') || '')) await toggle.click();
  }
  await send(page, page.locator('textarea').last());
  if (!web) {
    const allow = byButton(page, local('Allow', 'Permitir'));
    await allow.waitFor({ timeout });
    const value = (await allow.locator('../../..').locator('pre').first().innerText()).trim();
    if (value !== '$ wc -l field-guide.md') throw new Error(`Unexpected command; not approved: ${value}`);
    await page.getByText('read_file', { exact: true }).first().waitFor();
    await pause(page, 1800);
    await allow.click();
    await allow.waitFor({ state: 'hidden', timeout });
    await page.locator('pre')
      .filter({ hasText: /^(?:\[exit 0[^\]]*\]\s*)?\s*4\s+field-guide\.md\s*$/ })
      .first().waitFor({ timeout });
    return;
  }
  if (env.RECORD_WEB_MODE === 'fetch') {
    note('agent-web live path: web_fetch https://example.com');
    await approveFetch(page, /example\.com/i);
    return;
  }
  await approve(page, async (scope, value) => /python/i.test(value)
    && await scope.getByText('web_search', { exact: true }).isVisible());
  const outcome = await settleSearch(page);
  if (outcome === 'fetched') {
    note('agent-web live path: DuckDuckGo web_search plus web_fetch');
    return;
  }
  const blocked = outcome !== 'results';
  const fetchPrompt = blocked ? env.RECORD_FETCH_PROMPT : env.RECORD_PYTHON_FETCH;
  const pattern = blocked ? /example\.com/i : /docs\.python\.org/i;
  note(blocked
    ? `agent-web live path: search ${outcome}; falling back to web_fetch https://example.com`
    : 'agent-web live path: DuckDuckGo web_search, then web_fetch https://docs.python.org/3/');
  await sendText(page, fetchPrompt);
  await approveFetch(page, pattern);
}

async function voice(page) {
  await open(page);
  const response = await page.request.get(`${env.RECORD_URL}/api/rag/v1/voice/capabilities`);
  if (!response.ok() || !(await response.json()).stt?.available) {
    throw new Skip('No local STT backend is available; install the voice extras or enable macOS speech recognition.');
  }
  const stt = page.waitForResponse(response =>
    response.url().endsWith('/v1/voice/stt') && response.ok(), { timeout });
  const tts = page.waitForResponse(response =>
    response.url().includes('/v1/voice/tts') && response.ok(), { timeout }).catch(() => null);
  await byButton(page, local('Call mode', 'Modo llamada')).click();
  const data = await (await stt).json();
  const transcript = data.text?.trim();
  if (!transcript) throw new Error('The fake microphone produced no transcript');
  await page.locator('[data-call-state="speaking"] .voice-call-caption')
    .filter({ hasText: /\S/ }).waitFor({ timeout });
  const spoken = await tts;
  if (spoken) {
    const body = await spoken.body();
    if (body.length) fs.writeFileSync(path.join(env.RECORD_SCRATCH, 'reply.wav'), body);
  } else {
    console.error('voice: reply audio was not captured');
  }
  await pause(page);
  await byButton(page, local('Exit call mode', 'Salir del modo llamada')).click();
  await page.getByText(transcript, { exact: true }).last().waitFor({ timeout });
}

async function main() {
  const args = env.RECORD_MIC ? [
    '--use-fake-ui-for-media-stream',
    '--use-fake-device-for-media-stream',
    `--use-file-for-fake-audio-capture=${env.RECORD_MIC}`,
  ] : [];
  const browser = await chromium.launch({ args });
  try {
    if (env.RECORD_CLIP === 'chat-rag') {
      const seed = await contextFor(browser, false);
      try {
        await indexFolder(await seed.newPage(), false);
      } finally {
        await seed.close();
      }
    }
    const context = await contextFor(browser, true);
    const page = await context.newPage();
    if (env.RECORD_CLIP === 'voice-call') {
      page.on('response', async response => {
        try {
          if (!response.url().endsWith('/v1/voice/tts') || !response.ok()) return;
          const body = await response.body();
          if (body.length) fs.writeFileSync(path.join(env.RECORD_SCRATCH, 'reply.wav'), body);
        } catch {
          // Playback still uses the response Playwright buffered.
        }
      });
    }
    const video = page.video();
    try {
      const scenarios = {
        'chat-rag': chat,
        index: p => indexFolder(p, true),
        'agent-approval': p => agent(p, false),
        'agent-web': p => agent(p, true),
        pair,
        'voice-call': voice,
      };
      await scenarios[env.RECORD_CLIP](page);
      await pause(page, 2200);
    } catch (error) {
      await page.screenshot({ path: path.join(env.RECORD_SCRATCH, 'failure.png') }).catch(() => {});
      throw error;
    } finally {
      await context.close();
    }
    await video.saveAs(path.join(env.RECORD_SCRATCH, 'browser.webm'));
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error instanceof Skip ? error.message : error);
  process.exitCode = error instanceof Skip ? 77 : 1;
});
