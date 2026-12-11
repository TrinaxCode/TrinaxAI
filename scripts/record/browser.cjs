'use strict';

const path = require('node:path');
const { chromium } = require(process.env.RECORD_PLAYWRIGHT);

const env = process.env;
const lang = env.RECORD_LANG;
const local = (en, es) => lang === 'es' ? es : en;
const dimensions = { width: 1280, height: 720 };
const pause = (page, ms = 900) => page.waitForTimeout(ms);
const byButton = (page, name) => page.getByRole('button', { name, exact: true });
const timeout = 95_000;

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
      // let the product select its actual local STT fallback.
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

async function agent(page, web) {
  await open(page, '#/agent');
  if (web) {
    const toggle = page.getByRole('button', { name: /Web search (on|off)|Búsqueda web (activada|desactivada)/i });
    if (!await toggle.isVisible()) {
      // Wait for the interface before deciding that a feature is absent.
      await page.locator('textarea').waitFor();
      if (!await toggle.isVisible()) throw new Skip('Agent web control is not available in this checkout.');
    }
    if (/off|desactivada/i.test(await toggle.getAttribute('aria-label') || '')) await toggle.click();
  }
  await send(page, page.locator('textarea').last());
  const allow = byButton(page, local('Allow', 'Permitir'));
  await allow.waitFor({ timeout });
  const preview = allow.locator('../../..').locator('pre').first();
  const value = (await preview.innerText()).trim();
  if (!web && value !== '$ wc -l field-guide.md') throw new Error(`Unexpected command; not approved: ${value}`);
  if (web && (!/python/i.test(value) || !await allow.locator('../../../..')
    .getByText('web_search', { exact: true }).isVisible())) {
    throw new Error('Unexpected web tool request; not approved');
  }
  if (!web) await page.getByText('read_file', { exact: true }).first().waitFor();
  await pause(page, 1800);
  await allow.click();
  await allow.waitFor({ state: 'hidden', timeout });
  if (!web) await page.locator('pre')
    .filter({ hasText: /^(?:\[exit 0[^\]]*\]\s*)?\s*4\s+field-guide\.md\s*$/ })
    .first().waitFor({ timeout });
  else await page.locator('pre').filter({ hasText: /https?:\/\/(?:docs\.)?python\.org/i }).first().waitFor({ timeout });
}

async function voice(page) {
  await open(page);
  const response = await page.request.get(`${env.RECORD_URL}/api/rag/v1/voice/capabilities`);
  if (!response.ok() || !(await response.json()).stt?.available) {
    throw new Skip('No local STT backend is available; install the voice extras or enable macOS speech recognition.');
  }
  const stt = page.waitForResponse(response =>
    response.url().endsWith('/v1/voice/stt') && response.ok(), { timeout });
  await byButton(page, local('Call mode', 'Modo llamada')).click();
  const data = await (await stt).json();
  const transcript = data.text?.trim();
  if (!transcript) throw new Error('The fake microphone produced no transcript');
  await page.locator('[data-call-state="speaking"] .voice-call-caption')
    .filter({ hasText: /\S/ }).waitFor({ timeout });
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
