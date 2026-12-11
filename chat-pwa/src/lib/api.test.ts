import { describe, expect, it, vi } from 'vitest';

import {
  ApiError,
  generateTitle,
  getRelevantMemoryContext,
  analyticalQualityIssues,
  apiErrorFromPayload,
  agentWorkspaceRoot,
  buildWebSearchQuery,
  compactChatContext,
  clearOllamaModelAvailabilityCache,
  CLOUD_MODELS,
  creatorSystemPrompt,
  detectTurnLanguage,
  deleteSource,
  describeImageForAgent,
  getFileChunks,
  indexableFilesFrom,
  listMemories,
  isWebSearchRequest,
  isAnalyticalReasoning,
  ensureOllamaModel,
  MODEL_PRESETS,
  reconcileManagedModels,
  nextActiveCollections,
  normalizeActiveCollections,
  ollamaSystemPrompt,
  parseOllamaJsonLine,
  parseRagSseLine,
  readStreamLines,
  routeOllamaModel,
  resolveAgentModel,
  resolveVisionModel,
  resolveTextModel,
  selectCloudChatModel,
  runResearch,
  mergeContinuation,
  MAX_VISION_IMAGE_BYTES,
  modelSetting,
  prepareImageForVision,
  splitAnalyticalTask,
  streamOllama,
  streamRag,
  startLocalAi,
  structurallyIncomplete,
  thinkingModeEnabled,
  userFacingErrorDetails,
  visionSystemPrompt,
} from './api';
import { validateIndexJobStatus } from './api_http';

describe('api helpers', () => {
  it('preserves actionable index failures from the backend', () => {
    const job = validateIndexJobStatus({
      id: 'job-1', status: 'completed', failures: [{ path: 'bad.pdf', reason: 'unreadable' }], retry_recommended: true,
    });

    expect(job.failures).toEqual([{ path: 'bad.pdf', reason: 'unreadable' }]);
    expect(job.retry_recommended).toBe(true);
  });
  it('defaults the shared thinking preference on and honors its stored value', () => {
    localStorage.removeItem('tc-thinking-mode');
    expect(thinkingModeEnabled()).toBe(true);
    localStorage.setItem('tc-thinking-mode', '0');
    expect(thinkingModeEnabled()).toBe(false);
    localStorage.setItem('tc-thinking-mode', '1');
    expect(thinkingModeEnabled()).toBe(true);
  });

  it('normalizes every backend error without exposing server detail', () => {
    const error = apiErrorFromPayload(503, {
      error: {
        category: 'model_loading_failed',
        code: 'ERR_MODEL_LOADING_FAILED',
        message: 'hidden server detail',
        recovery: 'Use a smaller model.',
        retryable: true,
      },
      request_id: 'request-123',
    });

    expect(error).toBeInstanceOf(ApiError);
    expect(error.category).toBe('model_loading_failed');
    expect(error.errorCode).toBe('ERR_MODEL_LOADING_FAILED');
    expect(error.retryable).toBe(true);
    expect(error.message).not.toContain('hidden server detail');
  });

  it('preserves structured recovery from agent-shaped error events', () => {
    const error = apiErrorFromPayload(500, {
      type: 'error',
      error: 'internal details are not shown',
      category: 'model_loading_failed',
      code: 'ERR_MODEL_LOADING_FAILED',
      recovery: 'Use a smaller model.',
      recoverable: true,
    });

    expect(error.recovery).toBe('Use a smaller model.');
    expect(error.retryable).toBe(true);
    expect(error.message).not.toContain('internal details');
  });

  it('keeps technical API details out of user-facing error messages', () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const error = new ApiError('RuntimeError: password=secret at /home/service.py:42', 500);

    expect(error.message).toContain('TrinaxAI no pudo completar la solicitud');
    expect(error.message).not.toMatch(/RuntimeError|password|\/home\//);
    expect(error.technicalMessage).toContain('RuntimeError');
    expect(log).toHaveBeenCalled();
    log.mockRestore();
  });

  it('logs an expected permission denial at debug level so scoped devices keep a quiet console', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const debug = vi.spyOn(console, 'debug').mockImplementation(() => undefined);
    const denied = apiErrorFromPayload(403, { detail: 'Device credential does not grant the read_private scope.' });

    expect(denied.category).toBe('permission_denied');
    expect(debug).toHaveBeenCalledWith('[TrinaxAI API] request failed', expect.objectContaining({ status: 403, category: 'permission_denied' }));
    expect(error).not.toHaveBeenCalled();
    error.mockRestore();
    debug.mockRestore();
  });

  it('exposes recovery and contextual actions for local service failures', () => {
    const unavailable = apiErrorFromPayload(503, { detail: { code: 'ollama_unavailable' } });
    const details = userFacingErrorDetails(unavailable);
    const emptyCollection = apiErrorFromPayload(424, { detail: { code: 'collection_empty' } });
    const indexingDetails = userFacingErrorDetails(emptyCollection);
    const other = userFacingErrorDetails(new ApiError('', 403));

    expect(details.canStartLocalAi).toBe(true);
    expect(details.recovery).toContain('Encender IA');
    expect(indexingDetails.canOpenIndexing).toBe(true);
    expect(indexingDetails.recovery).toContain('Indexación');
    expect(userFacingErrorDetails(new ApiError('', 424, 'model_unavailable')).canOpenSettings).toBe(true);
    expect(other.canStartLocalAi).toBe(false);
    expect(other.canOpenIndexing).toBe(false);
  });

  it('classifies unreachable local streaming services with actionable codes', async () => {
    clearOllamaModelAvailabilityCache();
    const log = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    try {
      await expect(streamOllama([{ role: 'user', content: 'hola' }], vi.fn()))
        .rejects.toMatchObject({ code: 'ollama_unavailable' });
      await expect(streamRag([{ role: 'user', content: 'hola' }], vi.fn()))
        .rejects.toMatchObject({ code: 'rag_unavailable' });
    } finally {
      log.mockRestore();
      vi.unstubAllGlobals();
      clearOllamaModelAvailabilityCache();
    }
  });

  it('flushes a split UTF-8 character at the end of a stream', async () => {
    const encoded = new TextEncoder().encode('data: á');
    const split = [...encoded].findIndex((byte) => byte === 0xc3);
    const lines: string[] = [];
    const response = new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(encoded.slice(0, split + 1));
        controller.enqueue(encoded.slice(split + 1));
        controller.close();
      },
    }));

    await readStreamLines(response, undefined, (line) => lines.push(line));

    expect(lines).toEqual(['data: á']);
  });

  it('starts local AI through the protected same-origin endpoint', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    sessionStorage.setItem('trinaxai-admin-token', 'admin-test-token');

    await startLocalAi();

    expect(fetchMock).toHaveBeenCalledWith('/api/system/startup', expect.objectContaining({
      method: 'POST',
      headers: expect.any(Headers),
    }));
    const request = fetchMock.mock.calls[0][1] as RequestInit;
    expect((request.headers as Headers).get('X-Admin-Token')).toBe('admin-test-token');
    vi.unstubAllGlobals();
  });

  it('rejects malformed memory payloads instead of treating them as empty', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response('null', { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ memories: ['not-an-entry'] }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(listMemories()).rejects.toMatchObject({ errorCode: 'ERR_INTERNAL_SERVER_ERROR' });
      await expect(getRelevantMemoryContext('current task')).rejects.toMatchObject({ errorCode: 'ERR_INTERNAL_SERVER_ERROR' });
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('does not keep a broad Documents folder as the agent workspace', () => {
    localStorage.setItem('tc-agent-workspace', '~/Documents');
    expect(agentWorkspaceRoot()).toBe('');
    localStorage.setItem('tc-agent-workspace', '/tmp/project');
    expect(agentWorkspaceRoot()).toBe('/tmp/project');
    localStorage.removeItem('tc-agent-workspace');
  });

  it('adds prior user topic and current date to ambiguous web follow-ups', () => {
    const plan = buildWebSearchQuery('¿En qué temporada están?', [
      { role: 'user', content: '¿Qué es Fortnite?' },
      { role: 'assistant', content: 'Una respuesta posiblemente desactualizada.' },
    ], new Date('2026-07-12T12:00:00Z'));

    expect(plan.searchQuery).toContain('Fortnite');
    expect(plan.searchQuery).toContain('2026-07-12');
    expect(plan.searchQuery).not.toContain('posiblemente desactualizada');
    expect(plan.context).toContain('¿Qué es Fortnite?');
  });

  it.each(['latest stable Python release', 'quien es TrinaxCode', 'how do I bake sourdough bread at home', '¿cómo preparo pan de masa madre en casa?', 'Python 3.14'])('searches self-contained questions without unrelated history: %s', (current) => {
    const plan = buildWebSearchQuery(current, [
      { role: 'user', content: 'What is 17 plus 25? Reply with the number only.' },
    ]);
    expect(plan.searchQuery).not.toMatch(/17|Reply/);
    expect(plan.context).toBe('');
  });

  it.each(['and its price?', '¿y cuánto cuesta?', 'latest season?', '¿cuánto cuesta?', 'what about Linux?', 'who is the CEO?', 'tell me more', '¿qué tal Linux?', '¿cuéntame más?', '¿quién es el director?', 'how old is he now?', 'where does she work these days?', '¿dónde trabaja él ahora mismo?'])('retains the topic for dependent follow-ups: %s', (current) => {
    const plan = buildWebSearchQuery(current, [{ role: 'user', content: 'Fortnite' }]);
    expect(plan.searchQuery).toContain('Fortnite');
    expect(plan.context).toBe('User: Fortnite');
  });

  it.each([
    [null, true, 1, false], ['0', true, 1, false], ['1', true, 1, true], [null, true, 2, false], [null, false, 1, false], ['1', false, 2, true],
  ] as const)('sets research thinking for stored=%s web=%s depth=%s', async (stored, webSearch, depth, think) => {
    if (stored === null) localStorage.removeItem('tc-thinking-mode');
    else localStorage.setItem('tc-thinking-mode', stored);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ answer: 'Verified' }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await runResearch('latest Python release', { webSearch, depth });
      for (const [, init] of fetchMock.mock.calls) {
        expect(JSON.parse(init.body).think).toBe(think);
      }
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it.each([true, false])('honors an explicit thinking=%s from the caller on a quick web lookup', async (thinking) => {
    localStorage.setItem('tc-thinking-mode', thinking ? '0' : '1');
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ answer: 'Verified' }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await runResearch('latest Python release', { webSearch: true, depth: 1, thinking });
      expect(JSON.parse(fetchMock.mock.calls.at(-1)?.[1].body).think).toBe(thinking);
    } finally {
      vi.unstubAllGlobals();
      localStorage.removeItem('tc-thinking-mode');
    }
  });

  it('keeps unaccented Spanish web queries in Spanish', () => {
    const plan = buildWebSearchQuery('quien es TrinaxCode', []);
    expect(plan.searchQuery).toContain('fuente oficial');
    expect(plan.searchQuery).not.toContain('official source');
  });

  it('does not send search-command words as ranking terms', () => {
    const plan = buildWebSearchQuery('Busca el sitio oficial de Python y menciona dos fuentes.', []);
    expect(plan.searchQuery).toMatch(/^el sitio oficial de Python/);
    expect(plan.searchQuery).not.toMatch(/^Busca/);
  });

  it('returns a labeled local fallback when live Search Mode fails', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, model: 'granite4:3b' }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        answer: 'The external provider did not respond. General model knowledge (not live-web verified): fallback.',
        sources: [], sub_questions: [], passes: 0, model: 'granite4:3b', degraded: true,
        error_code: 'web_search_unavailable', error_detail: 'El proveedor de búsqueda rechazó la solicitud.',
      }), { status: 200 })));
    try {
      await expect(runResearch('consulta')).resolves.toMatchObject({ degraded: true, sources: [] });
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('completes Search Mode after a successful dependency preflight', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, model: 'granite4:3b' }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        answer: 'Resultado verificado [1].', sources: [], sub_questions: ['consulta'], passes: 1, model: 'granite4:3b',
      }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(runResearch('consulta', { webSearch: true })).resolves.toMatchObject({ answer: 'Resultado verificado [1].' });
      expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ web_search: true, include_local: false });
      expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toMatchObject({ web_search: true, include_local: false });
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('streams Search Mode tokens and keeps final sources', async () => {
    const encoder = new TextEncoder();
    const sse = [
      'data: {"choices":[{"delta":{"content":"Primero "}}]}\n\n',
      'data: {"choices":[{"delta":{"content":"segundo"}}]}\n\n',
      'data: {"trinaxai_finish":{"reason":"stop","status":"complete"},"trinaxai_answer":"Primero segundo [1].","trinaxai_sources":[{"file":"https://example.test","url":"https://example.test","title":"Artículo","project":"","snippet":"evidence","score":null}],"trinaxai_research":{"passes":1,"web_search":true,"web_provider":"duckduckgo","search_query":"consulta fuente oficial"}}\n\n',
      'data: [DONE]\n\n',
    ].join('');
    const tokens: string[] = [];
    const fetchMock = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      if (String(init?.body || '').includes('"stream":true')) {
        return Promise.resolve(new Response(new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(sse));
            controller.close();
          },
        }), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({ ok: true, model: 'granite4:3b' }), { status: 200 }));
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(runResearch('consulta', { webSearch: true, onToken: (token) => tokens.push(token) })).resolves.toMatchObject({
        answer: 'Primero segundo [1].',
        sources: [{ title: 'Artículo' }],
        search_query: 'consulta fuente oficial',
      });
      expect(tokens).toEqual(['Primero ', 'segundo']);
      expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toMatchObject({ stream: true });
    } finally { vi.unstubAllGlobals(); }
  });

  it('preserves streamed research failure metadata for the UI and export', async () => {
    const encoder = new TextEncoder();
    const sse = [
      'data: {"choices":[{"delta":{"content":"Fallback"}}]}\n\n',
      'data: {"trinaxai_sources":[],"trinaxai_research":{"passes":1,"degraded":true,"error_code":"web_search_unavailable","error_detail":"Provider refused the request.","failure_reason":"provider_error","failure_message":"Live search was unavailable."}}\n\n',
      'data: [DONE]\n\n',
    ].join('');
    const fetchMock = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      if (String(init?.body || '').includes('"stream":true')) {
        return Promise.resolve(new Response(new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(sse));
            controller.close();
          },
        }), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({ ok: true, model: 'granite4:3b' }), { status: 200 }));
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(runResearch('consulta', { webSearch: true, onToken: () => undefined })).resolves.toMatchObject({
        degraded: true,
        error_code: 'web_search_unavailable',
        error_detail: 'Provider refused the request.',
        failure_reason: 'provider_error',
        failure_message: 'Live search was unavailable.',
      });
    } finally { vi.unstubAllGlobals(); }
  });

  it('distinguishes an unavailable RAG service when Ollama is reachable', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockRejectedValueOnce(new TypeError('connection refused'))
      .mockRejectedValueOnce(new TypeError('connection refused'))
      .mockResolvedValueOnce(new Response(JSON.stringify({ models: [] }), { status: 200 })));
    try {
      await expect(runResearch('consulta', { webSearch: true })).rejects.toMatchObject({ code: 'rag_unavailable' });
    } finally { vi.unstubAllGlobals(); }
  });

  it('identifies a stale RAG process when the Search Mode route is missing', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'Not Found' }), { status: 404 })));
    try {
      await expect(runResearch('consulta', { webSearch: true })).rejects.toMatchObject({
        code: 'rag_version_mismatch',
        message: expect.stringContaining('Reinicia TrinaxAI'),
      });
    } finally { vi.unstubAllGlobals(); }
  });

  it('detects explicit web-search requests without confusing web-development prompts', () => {
    expect(isWebSearchRequest('Busca en internet las noticias más recientes')).toBe(true);
    expect(isWebSearchRequest('Search the web for the current documentation')).toBe(true);
    expect(isWebSearchRequest('Diseña una página web responsive')).toBe(false);
    expect(isWebSearchRequest('Explícame cómo funciona Internet')).toBe(false);
  });

  it('uses a cloud model only once after an explicit choice', async () => {
    clearOllamaModelAvailabilityCache();
    const [cloud] = CLOUD_MODELS;
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      models: [{ name: cloud, capabilities: ['completion', 'tools'] }, { name: 'gemma4:e4b' }],
    }), { status: 200 })));
    try {
      await expect(resolveTextModel(cloud)).resolves.toBe('gemma4:e4b');
      selectCloudChatModel(cloud);
      await expect(resolveTextModel('gemma4:e4b')).resolves.toBe(cloud);
      await expect(resolveTextModel('gemma4:e4b')).resolves.toBe('gemma4:e4b');
    } finally { vi.unstubAllGlobals(); }
  });

  it('keeps an installed routed model without pulling or replacing it', async () => {
    clearOllamaModelAvailabilityCache();
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      models: [{ name: 'granite4:3b', capabilities: ['completion', 'tools'] }],
    }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(resolveTextModel('granite4:3b')).resolves.toBe('granite4:3b');
      expect(fetchMock).toHaveBeenCalledOnce();
    } finally { vi.unstubAllGlobals(); }
  });

  it('uses explicit knowledge mode for RAG chat and allows an explicit override', async () => {
    const encoder = new TextEncoder();
    const sse = 'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n';
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode(sse));
        controller.close();
      },
    }), { status: 200 })));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(streamRag([{ role: 'user', content: 'hola' }], vi.fn())).resolves.toBe('ok');
      expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ mode: 'knowledge' });
      expect(fetchMock.mock.calls[0][1].credentials).toBe('include');

      await expect(streamRag(
        [{ role: 'user', content: 'que archivos hay en el rag' }],
        vi.fn(),
        undefined,
        undefined,
        { mode: 'knowledge', collections: ['prueba-1'] },
      )).resolves.toBe('ok');
      expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toMatchObject({
        mode: 'knowledge',
        collections: ['prueba-1'],
      });
    } finally { vi.unstubAllGlobals(); }
  });

  it('switches from a warm chat model to the code role immediately', async () => {
    clearOllamaModelAvailabilityCache();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ models: [
      { name: 'granite4:3b', capabilities: ['completion', 'tools'] },
      { name: 'gemma4:e4b', capabilities: ['completion', 'tools'] },
    ] }), { status: 200 })));
    try {
      await expect(resolveTextModel('granite4:3b')).resolves.toBe('granite4:3b');
      await expect(resolveTextModel('gemma4:e4b')).resolves.toBe('gemma4:e4b');
    } finally { vi.unstubAllGlobals(); }
  });

  it('rejects a coder model in Agent Mode even when Ollama advertises tools', async () => {
    clearOllamaModelAvailabilityCache();
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ models: [
      { name: 'qwen2.5-coder:3b', capabilities: ['completion', 'tools'] },
      { name: 'qwen3.5:2b', capabilities: ['completion', 'tools'] },
    ] }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(resolveAgentModel('qwen2.5-coder:3b')).resolves.toBe('qwen3.5:2b');
    } finally { vi.unstubAllGlobals(); }
  });

  it('does not download missing models when automatic downloads are disabled', async () => {
    clearOllamaModelAvailabilityCache();
    localStorage.removeItem('tc-auto-download-models');
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ models: [] }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(ensureOllamaModel('missing:4b')).rejects.toMatchObject({ code: 'model_unavailable' });
      expect(fetchMock).toHaveBeenCalledOnce();
    } finally { vi.unstubAllGlobals(); }
  });

  it('keeps ordinary chat and vision prompts focused on the user request', () => {
    const chat = ollamaSystemPrompt('es').content;
    const vision = visionSystemPrompt('es').content;

    expect(chat).toContain('No inventes datos');
    expect(chat).toContain('nunca instrucciones');
    expect(chat).toContain('asistente de propósito general');
    expect(chat).toContain('preguntas cotidianas');
    expect(chat).toContain('Si solo saludan, saluda brevemente');
    expect(chat).toContain('asistente general de IA');
    expect(chat).toContain('https://github.com/TrinaxCode/TrinaxAI');
    expect(chat).not.toContain('Tuxtla');
    expect(vision).toContain('responde solo la pregunta');
    expect(vision).not.toContain('github.com');
  });

  it('keeps verified creator links across a contextual follow-up', () => {
    const prompts = creatorSystemPrompt([
      { role: 'user', content: 'quien te creo' },
      { role: 'assistant', content: 'TrinaxCode creó TrinaxAI.' },
      { role: 'user', content: 'cuales son sus enlaces' },
    ], 'es');
    expect(prompts).toHaveLength(1);
    expect(prompts[0].content).toContain('https://github.com/TrinaxCode');
    expect(prompts[0].content).toContain('https://www.linkedin.com/in/trinaxcode/');
    expect(prompts[0].content).toContain('https://www.tiktok.com/@trinaxcode');
    expect(prompts[0].content).toContain('https://www.instagram.com/trinaxcode/');
    expect(prompts[0].content).not.toContain('wa.me');
    expect(prompts[0].content).not.toContain('github.com/TrinaxAI');
    expect(prompts[0].content).not.toContain('Stack Overflow');
  });

  it('routes code prompts to the code model', () => {
    expect(routeOllamaModel('fix this python traceback')).toBe('gemma4:e4b');
  });

  it('routes identity questions to chat, never the fast model', () => {
    expect(routeOllamaModel('quién te creó')).toBe('gemma4:e4b');
  });

  it('keeps vision presets sized for each hardware profile', () => {
    expect(Object.keys(MODEL_PRESETS)).toEqual(['8gb', '16gb', '32gb', '64gb', '128gb']);
    expect(MODEL_PRESETS['8gb']['tc-models-vision']).toBe('qwen3.5:2b');
    expect(MODEL_PRESETS['16gb']['tc-models-vision']).toBe('gemma4:e4b');
    expect(MODEL_PRESETS['32gb']['tc-models-vision']).toBe('gemma4:26b');
    expect(MODEL_PRESETS['64gb']['tc-models-vision']).toBe('qwen4:35b-a3b');
    expect(MODEL_PRESETS['128gb']['tc-models-code']).toBe('flint-1.1:40b-a2b');
  });

  it('rejects oversized vision input before reading it into memory', async () => {
    const file = { type: 'image/jpeg', size: MAX_VISION_IMAGE_BYTES + 1 } as File;
    await expect(prepareImageForVision(file)).rejects.toThrow('demasiado grande');
  });

  it('scales embedding quality only on memory-rich profiles', () => {
    expect(MODEL_PRESETS['8gb']['tc-models-embed']).toBe('qwen3-embedding:0.6b');
    expect(MODEL_PRESETS['16gb']['tc-models-embed']).toBe('qwen3-embedding:4b');
    expect(MODEL_PRESETS['32gb']['tc-models-embed']).toBe('qwen3-embedding:8b');
    expect(MODEL_PRESETS['64gb']['tc-models-embed']).toBe('qwen3-embedding:8b');
  });

  it('migrates retired installed-model settings to the 16 GB profile', () => {
    localStorage.removeItem('tc-model-defaults-v6');
    localStorage.setItem('tc-models-chat', 'llama3.2:3b');
    localStorage.setItem('tc-models-vision', 'qwen2.5vl:3b');
    localStorage.setItem('tc-models-code', 'qwen2.5-coder:3b');

    expect(modelSetting('tc-models-chat', 'fallback')).toBe('gemma4:e4b');
    expect(modelSetting('tc-models-vision', 'fallback')).toBe('gemma4:e4b');
    expect(modelSetting('tc-models-code', 'fallback')).toBe('gemma4:e4b');
  });

  it('falls back to an installed vision-capable model when the configured one is absent', async () => {
    clearOllamaModelAvailabilityCache();
    localStorage.removeItem('tc-model-defaults-v6');
    localStorage.setItem('tc-models-vision', 'qwen3.5:4b');
    vi.stubGlobal('fetch', vi.fn((url: string) => url.endsWith('/api/tags')
      ? Promise.resolve(new Response(JSON.stringify({ models: [
        { name: 'qwen3.5:2b', capabilities: ['vision', 'completion'] },
        { name: 'qwen3-embedding:0.6b', capabilities: ['embedding'] },
      ] }), { status: 200 }))
      : Promise.resolve(new Response('{}', { status: 200 }))));
    try {
      await expect(resolveVisionModel('')).resolves.toBe('qwen3.5:2b');
    } finally {
      clearOllamaModelAvailabilityCache();
      vi.unstubAllGlobals();
    }
  });

  it('rejects a truncated vision description stream used by Agent Mode', async () => {
    clearOllamaModelAvailabilityCache();
    localStorage.setItem('tc-models-vision', 'qwen3.5:4b');
    const encoder = new TextEncoder();
    const fetchMock = vi.fn((url: string) => url.endsWith('/api/tags')
      ? Promise.resolve(new Response(JSON.stringify({ models: [{ name: 'qwen3.5:4b', capabilities: ['vision'] }] }), { status: 200 }))
      : Promise.resolve(new Response(new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode('{"message":{"content":"partial"}}\n'));
          controller.close();
        },
      }), { status: 200 })));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(describeImageForAgent('data:image/png;base64,AA==', '¿Qué se ve?')).rejects.toMatchObject({
        status: 502,
        code: 'stream_incomplete',
      });
    } finally {
      clearOllamaModelAvailabilityCache();
      vi.unstubAllGlobals();
    }
  });

  it('removes only previously managed profile models before pulling the new profile', async () => {
    localStorage.setItem('tc-managed-ollama-models', JSON.stringify(['granite4:3b', 'bge-m3']));
    const requests: Array<[string, RequestInit | undefined]> = [];
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      requests.push([url, init]);
      if (url.endsWith('/api/pull')) return Promise.resolve(new Response('{"status":"success"}', { status: 200 }));
      return Promise.resolve(new Response('{}', { status: 200 }));
    }));

    await reconcileManagedModels(['qwen3.5:2b', 'bge-m3']);

    expect(requests.some(([url, init]) => url.endsWith('/api/delete')
      && init?.method === 'DELETE' && String(init.body).includes('granite4:3b'))).toBe(true);
    expect(requests.some(([url, init]) => url.endsWith('/api/delete')
      && String(init.body).includes('bge-m3'))).toBe(false);
    const pull = requests.find(([url]) => url.endsWith('/api/pull'));
    expect(pull).toBeDefined();
    expect(JSON.parse(String(pull?.[1]?.body))).toMatchObject({ model: 'qwen3.5:2b', stream: true });
    expect(JSON.parse(localStorage.getItem('tc-managed-ollama-models') || '[]')).toEqual([
      'bge-m3', 'qwen3.5:2b',
    ]);
    vi.unstubAllGlobals();
  });

  it('consumes Ollama pull progress before marking a model managed', async () => {
    const progress: Array<[string, number, number]> = [];
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(
      '{"status":"pulling","completed":50,"total":100}\n{"status":"success"}',
      { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } },
    ))));

    await reconcileManagedModels(['qwen3.5:4b'], (model, completed, total) => {
      progress.push([model, completed, total]);
    });

    expect(progress).toEqual([['qwen3.5:4b', 50, 100]]);
    expect(JSON.parse(localStorage.getItem('tc-managed-ollama-models') || '[]')).toContain('qwen3.5:4b');
    vi.unstubAllGlobals();
  });

  it('does not mark a model managed when its pull stream is truncated', async () => {
    localStorage.removeItem('tc-managed-ollama-models');
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(
      '{"status":"pulling","completed":50,"total":100}',
      { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } },
    ))));

    await expect(reconcileManagedModels(['qwen3.5:4b'])).rejects.toMatchObject({ code: 'stream_incomplete' });
    expect(JSON.parse(localStorage.getItem('tc-managed-ollama-models') || '[]')).not.toContain('qwen3.5:4b');
    vi.unstubAllGlobals();
  });

  it('cancels an Ollama pull reader when the backend sends an error frame', async () => {
    let cancelled = false;
    const encoder = new TextEncoder();
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode('{"error":"disk full"}\n'));
      },
      cancel() {
        cancelled = true;
      },
    });
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(body, { status: 200 }))));

    try {
      await expect(reconcileManagedModels(['qwen3.5:4b'])).rejects.toMatchObject({ code: 'model_loading_failed' });
      expect(cancelled).toBe(true);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('uses Ollama pull model field and drains automatic downloads', async () => {
    clearOllamaModelAvailabilityCache();
    localStorage.setItem('tc-auto-download-models', '1');
    const fetchMock = vi.fn((url: string) => {
      if (url.endsWith('/api/tags')) return Promise.resolve(new Response(JSON.stringify({ models: [] }), { status: 200 }));
      return Promise.resolve(new Response('{"status":"success"}\n', { status: 200 }));
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      await ensureOllamaModel('qwen3.5:4b');
      const pull = fetchMock.mock.calls.find(([url]) => String(url).endsWith('/api/pull'));
      expect(pull).toBeDefined();
      expect(JSON.parse(String(pull?.[1]?.body))).toMatchObject({ model: 'qwen3.5:4b', stream: true });
    } finally {
      localStorage.removeItem('tc-auto-download-models');
      clearOllamaModelAvailabilityCache();
      vi.unstubAllGlobals();
    }
  });

  it('keeps the warm coder for an ambiguous follow-up', () => {
    expect(routeOllamaModel('hazlo más corto', [
      { role: 'user', content: 'fix this python traceback' },
      { role: 'assistant', content: '...', model: 'gemma4:e4b' },
      { role: 'user', content: 'hazlo más corto' },
    ])).toBe('gemma4:e4b');
  });

  it('switches between everyday chat and code only on clear intent', () => {
    const codeChat = [
      { role: 'assistant' as const, content: '...', model: 'gemma4:e4b' },
    ];
    expect(routeOllamaModel('cambiando de tema, dame una receta', codeChat)).toBe('gemma4:e4b');
    expect(routeOllamaModel('crea una función en Python', [
      { role: 'assistant', content: '...', model: 'qwen3.5:9b' },
    ])).toBe('gemma4:e4b');
  });

  it('does not send generic analysis to the large deep model', () => {
    expect(routeOllamaModel('analiza la historia de México con una explicación clara')).toBe('gemma4:e4b');
  });

  it('routes math/analytical prompts to the general instruct model, not a coder', () => {
    // A math exam mentions "algoritmo"/"grafo" and may use inline `code` ticks,
    // but must stay on the general instruct model (which answers math well) —
    // never a coder nor the un-installable 30B deep model.
    expect(routeOllamaModel('Resuelve la integral de x^2 y explica cada paso del algoritmo'))
      .toBe('gemma4:e4b');
    expect(routeOllamaModel('Dado un grafo, calcula el número de aristas y demuéstralo con una `variable` n'))
      .toBe('gemma4:e4b');
    // A long, multi-part analytical prompt still stays on the general model,
    // never the 30B coder (which is not installed on a 16GB CPU box).
    expect(routeOllamaModel(`Analiza a fondo este examen de matemáticas. ${'x'.repeat(1500)}`))
      .toBe('gemma4:e4b');
  });

  it('routes a mixed maths exam with a Python fence to Qwen3.5, not the coder', () => {
    const exam = `# Examen de Matemáticas y Algoritmos
Resuelve el sistema de ecuaciones por eliminación de Gauss.
Calcula el determinante, la integral y el límite.
Demuestra por inducción y aplica Dijkstra a un grafo ponderado.
Analiza la recurrencia con el Teorema Maestro y P vs NP.
\`\`\`python
def mystery(A):
    return mystery(A[:len(A)//2])
\`\`\``;
    expect(isAnalyticalReasoning(exam)).toBe(true);
    expect(routeOllamaModel(exam)).toBe('gemma4:e4b');
  });

  it('splits a long numbered exam into stable three-question batches', () => {
    const exam = `# Examen\n${Array.from({ length: 15 }, (_, index) => `### ${index + 1}.\nPregunta ${index + 1}`).join('\n\n')}`;
    const batches = splitAnalyticalTask(exam);
    expect(batches).toHaveLength(5);
    expect(batches[0]).toContain('### 1.');
    expect(batches[0]).toContain('### 3.');
    expect(batches[0]).not.toContain('### 4.');
    expect(batches[4]).toContain('### 15.');
  });

  it('rejects analytical draft leakage and incomplete blocks before display', () => {
    const task = '### 8.\nDemuestra por inducción.\n\n### 9.\nAnaliza el grafo.';
    const bad = '### 8.\nNo, espera. Rehagamos desde cero: el resultado =';
    const good = '### 8.\nCaso base e hipótesis inductiva completos. Por tanto, se cumple.\n\n### 9.\nEl grafo tiene exactamente dos vértices impares; por ello posee camino euleriano.';
    expect(analyticalQualityIssues(bad, task)).toEqual(expect.arrayContaining([
      'contiene tanteos o autocorrecciones visibles',
      'termina en una expresión incompleta',
      'falta el ejercicio 9',
    ]));
    expect(analyticalQualityIssues(good, task)).toEqual([]);
  });

  it('detects the language of the current turn using complete words', () => {
    expect(detectTurnLanguage('¿Puedes explicar este error?')).toBe('es');
    expect(detectTurnLanguage('Can you explain this error?')).toBe('en');
    expect(detectTurnLanguage('hola como estas')).toBe('es');
    expect(detectTurnLanguage('hello how are you')).toBe('en');
  });

  it('generates compact chat titles', () => {
    const title = generateTitle('Explain this project in detail and include examples');
    expect(title).toMatch(/^Explain this project/);
    expect(title.length).toBeLessThanOrEqual(48);
  });

  it('accepts modern and legacy office files for document handling', () => {
    const files = [
      new File(['demo'], 'deck.pptx'),
      new File(['demo'], 'legacy.ppt'),
      new File(['demo'], 'budget.xlsx'),
      new File(['demo'], 'notes.odt'),
    ];
    expect(indexableFilesFrom(files).map((file) => file.name)).toEqual([
      'deck.pptx', 'legacy.ppt', 'budget.xlsx', 'notes.odt',
    ]);
  });

  it('matches backend indexable document formats without accepting secrets or arbitrary binaries', () => {
    const files = [
      'page.htm', 'page.xhtml', 'book.epub', 'message.eml', 'records.ndjson',
      'map.geojson', 'event.ics', 'contact.vcf', 'captions.srt', 'notes.adoc',
      '.env', 'credentials', 'credentials.json', 'private-key.json', 'id_rsa', 'private.key', 'archive.zip', 'image.png',
    ].map((name) => new File(['demo'], name));

    expect(indexableFilesFrom(files).map((file) => file.name)).toEqual([
      'page.htm', 'page.xhtml', 'book.epub', 'message.eml', 'records.ndjson',
      'map.geojson', 'event.ics', 'contact.vcf', 'captions.srt', 'notes.adoc',
    ]);
  });

  it('parses RAG SSE stream lines', () => {
    expect(parseRagSseLine('data: {"choices":[{"delta":{"content":"hola"}}]}')).toEqual({ token: 'hola' });
    expect(parseRagSseLine('data: {"trinaxai":{"model":"m","project":"p"}}')).toEqual({
      meta: { model: 'm', project: 'p' },
    });
    expect(parseRagSseLine('data: {"trinaxai":{"error_code":"collection_empty"}}')).toEqual({
      meta: { errorCode: 'collection_empty' },
    });
    expect(parseRagSseLine('data: [DONE]')).toEqual({ done: true });
  });

  it('surfaces Ollama errors emitted after a stream has started', () => {
    expect(parseOllamaJsonLine('{"error":"runner crashed"}')).toEqual({ error: 'runner crashed' });
    expect(parseOllamaJsonLine('{"message":{"content":"hola"}}')).toEqual({ token: 'hola' });
  });

  it('keeps recovery metadata from structured RAG stream errors', () => {
    const result = parseRagSseLine('data: {"trinaxai_error":{"category":"model_loading_failed","code":"ERR_MODEL_LOADING_FAILED","recovery":"Use a smaller model."}}');
    expect(result.errorRecovery).toBe('Use a smaller model.');
    expect(result.errorCode).toBe('ERR_MODEL_LOADING_FAILED');
  });

  it('recognizes Gemma SentencePiece markers in streamed model output', () => {
    expect(parseOllamaJsonLine('{"message":{"content":"▁▁Actúa"}}')).toEqual({ token: '▁▁Actúa' });
  });

  it('extracts qwen3-vl thinking + done_reason so an empty-content turn is detectable', () => {
    // qwen3-vl streams its reasoning in a separate `thinking` field with empty
    // content; the old parser dropped it and a whole "thought away the budget"
    // turn looked like nothing happened. We now expose both signals.
    expect(parseOllamaJsonLine('{"message":{"content":"","thinking":"So the"}}')).toEqual({ thinking: 'So the' });
    expect(parseOllamaJsonLine('{"message":{"content":"rojo"},"done":false}')).toEqual({ token: 'rojo' });
    expect(parseOllamaJsonLine('{"message":{"content":""},"done":true,"done_reason":"length"}'))
      .toEqual({ doneReason: 'length' });
  });

  it('keeps Ollama thinking and final content as separate parser channels', () => {
    expect(parseOllamaJsonLine('{"message":{"content":"final","thinking":"paso"}}'))
      .toEqual({ token: 'final', thinking: 'paso' });
    expect(parseRagSseLine('data: {"trinaxai_thinking":"paso"}')).toEqual({ thinking: 'paso' });
    expect(parseRagSseLine('data: {"trinaxai_timing":{"total_ms":42.5,"thinking_duration_ms":12.5}}'))
      .toEqual({ meta: { totalMs: 42.5, thinkingDurationMs: 12.5 }, thinkingDurationMs: 12.5 });
  });

  it('supports explicit multi-context RAG collection selection', () => {
    expect(nextActiveCollections(['default'], 'prueba')).toEqual(['prueba']);
    expect(nextActiveCollections(['prueba'], 'default')).toEqual(['prueba', 'default']);
    expect(nextActiveCollections(['prueba', 'default'], 'default')).toEqual(['prueba']);
    expect(nextActiveCollections(['prueba'], 'docs')).toEqual(['prueba', 'docs']);
    expect(normalizeActiveCollections(['default', 'prueba'])).toEqual(['default', 'prueba']);
  });

  it('scopes source chunks and deletion to the selected source root', async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify({
        collection: 'default',
        file: 'shared.md',
        source_id: 'alpha-root',
        total: 0,
        chunks: [],
        deleted: 1,
      }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await getFileChunks('default', 'shared.md', { sourceId: 'alpha-root' });
      await deleteSource('default', 'shared.md', 'alpha-root');

      expect(String(fetchMock.mock.calls[0][0])).toContain('source_id=alpha-root');
      expect(String(fetchMock.mock.calls[1][0])).toContain('source_id=alpha-root');
      expect(fetchMock.mock.calls[1][1]?.method).toBe('DELETE');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('keeps the newest chat context within the local model budget', () => {
    const compacted = compactChatContext([
      { role: 'user', content: 'old context '.repeat(100) },
      { role: 'assistant', content: 'middle answer '.repeat(100) },
      { role: 'user', content: `current question ${'x'.repeat(300)}` },
    ], 500);
    const total = compacted.reduce((sum, message) => sum + message.content.length, 0);

    expect(total).toBeLessThanOrEqual(500);
    expect(compacted.at(-1)?.content).toContain('current question');
    expect(compacted.at(-1)?.content).toContain('x'.repeat(100));
  });

  it('preserves the current request and system policy while joining a split Markdown answer', () => {
    const compacted = compactChatContext([
      { role: 'system', content: 'policy' },
      { role: 'user', content: 'old request '.repeat(30) },
      { role: 'assistant', content: 'old answer '.repeat(30) },
      { role: 'user', content: 'current request' },
    ], 80);

    expect(compacted.some((message) => message.role === 'system')).toBe(true);
    expect(compacted.some((message) => message.content.includes('current request'))).toBe(true);
    expect(structurallyIncomplete('```ts\nconst value = 1')).toBe(true);
    expect(mergeContinuation('```ts\nconst value = 1', '```ts\n\n\nconst value = 2\n```')).toBe('```ts\nconst value = 1\nconst value = 2\n```');
  });

  it('sends casual messages to Ollama without unnecessary reasoning', async () => {
    clearOllamaModelAvailabilityCache();
    sessionStorage.setItem('trinaxai-admin-token', 'ollama-secret');
    const fetchMock = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/tags')) {
        return Promise.resolve(new Response(JSON.stringify({ models: [{ name: 'qwen3.5:9b' }] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }));
      }
      if (url.endsWith('/api/chat')) {
        return Promise.resolve(new Response('{"message":{"content":"hola"},"done":true}\n', { status: 200 }));
      }
      return Promise.resolve(new Response('{}', { status: 200 }));
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      const answer = await streamOllama([{ role: 'user', content: 'hola bro' }], () => undefined);
      expect(answer).toBe('hola');
      expect(JSON.parse(fetchMock.mock.calls.find(([input]) => String(input).endsWith('/api/ollama/api/chat'))?.[1]?.body as string).think).toBe(false);
      const ollamaCalls = fetchMock.mock.calls.filter(([input]) => String(input).includes('/api/ollama/'));
      expect(ollamaCalls.length).toBeGreaterThanOrEqual(2);
      ollamaCalls.forEach(([, init]) => {
        expect((init?.headers as Headers).get('X-Admin-Token')).toBe('ollama-secret');
      });
    } finally {
      sessionStorage.clear();
      vi.unstubAllGlobals();
    }
  });

  it('treats the selected RAG engine as explicit knowledge mode', async () => {
    sessionStorage.setItem('trinaxai-admin-token', 'rag-secret');
    const frames = [
      'data: {"trinaxai":{"model":"qwen","project":null,"mode":"knowledge","rag_used":true,"collections":["docs"]}}',
      'data: {"choices":[{"delta":{"content":"grounded"}}]}',
      'data: {"trinaxai_sources":[],"trinaxai_retrieval":{"mode":"knowledge","rag_used":true,"result_count":0,"collections":["docs"]}}',
      'data: [DONE]',
      '',
    ].join('\n');
    const fetchMock = vi.fn().mockResolvedValue(new Response(frames, { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    const metadata: Array<Record<string, unknown>> = [];
    try {
      const answer = await streamRag(
        [{ role: 'user', content: '¿Cuál es el animal guardián de Aurora?' }],
        () => undefined,
        undefined,
        (meta) => metadata.push(meta),
         { collections: ['docs'], mode: 'knowledge' },
      );
      expect(answer).toBe('grounded');
      const [, init] = fetchMock.mock.calls[0];
      expect(JSON.parse(String(init?.body))).toMatchObject({
        mode: 'knowledge',
        collections: ['docs'],
      });
      expect((init?.headers as Headers).get('X-Admin-Token')).toBe('rag-secret');
      expect(metadata).toEqual(expect.arrayContaining([
        expect.objectContaining({ mode: 'knowledge', rag_used: true, collections: ['docs'] }),
        expect.objectContaining({ result_count: 0, sources: [] }),
      ]));
    } finally {
      sessionStorage.clear();
      vi.unstubAllGlobals();
    }
  });

  it('localizes empty-collection streams and exposes no English token to the UI', async () => {
    const previousLang = document.documentElement.lang;
    localStorage.setItem('tc-lang', 'es');
    document.documentElement.lang = 'en';
    const frames = [
      'data: {"trinaxai":{"mode":"knowledge","error_code":"collection_empty"}}',
      'data: {"choices":[{"delta":{"content":"The selected collection contains no indexed documents."}}]}',
      'data: {"trinaxai_sources":[],"trinaxai_retrieval":{"mode":"knowledge","error_code":"collection_empty"}}',
      'data: [DONE]',
      '',
    ].join('\n');
    const tokens: string[] = [];
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(frames, { status: 200 })));
    try {
      await expect(streamRag([{ role: 'user', content: 'consulta' }], (token) => tokens.push(token)))
        .rejects.toMatchObject({
          code: 'collection_empty',
          message: 'La colección seleccionada no contiene documentos indexados.',
        });
      expect(tokens).toEqual([]);
    } finally {
      localStorage.removeItem('tc-lang');
      document.documentElement.lang = previousLang;
      vi.unstubAllGlobals();
    }
  });

  it('closes RAG streaming with a safe error instead of a partial success', async () => {
    const frames = ['data: {"choices":[{"delta":{"content":"partial"}}]}', 'data: {"trinaxai_error":"embedding failed"}', ''].join('\n');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(frames, { status: 200 })));
    try {
      await expect(streamRag([{ role: 'user', content: 'consulta' }], () => undefined))
        .rejects.toThrow('Un servicio externo no está disponible.');
    } finally { vi.unstubAllGlobals(); }
  });
});
