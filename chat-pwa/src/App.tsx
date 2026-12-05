import { useState, useEffect, useLayoutEffect, useCallback, useMemo, lazy, Suspense, useRef } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { useTheme } from './theme/ThemeContext';
import { useI18n } from './i18n/I18nContext';
import Background from './components/Background';
import ErrorBoundary from './components/ErrorBoundary';
import ChatSidebar from './components/ChatSidebar';
import NetworkNotice from './components/NetworkNotice';
import { useChatHistory } from './hooks/useChatHistory';
import { onSharedStateUpdated, startSharedStateSync, syncSharedStateOnce } from './lib/sharedState';
import type { ChatEngine, ChatMessage, ChatSession } from './lib/api';
import type { AgentHandoff } from './components/chat/modeRouter';
import { DEVICE_ACCESS_REVOKED_EVENT, deviceSessionHasScope } from './lib/authHeaders';
import { createNewDeviceSession, startDeviceRevocationMonitor } from './lib/devicePairing';
import { wipeRevokedDeviceData } from './lib/deviceWipe';
import {
  formatAppRoute,
  parseAppRoute,
  type AppPage,
  type AppRoute,
  type DocsSection,
  type SettingsSection,
} from './lib/appRoute';

const Settings = lazy(() => import('./components/Settings'));
const OnboardingWizard = lazy(() => import('./components/OnboardingWizard'));
const DeviceSetupChoice = lazy(() => import('./components/DeviceSetupChoice'));
const Docs = lazy(() => import('./components/Docs'));
const KnowledgeBrowser = lazy(() => import('./components/KnowledgeBrowser'));
// Markdown, math rendering, voice and attachment support make the chat view
// the heaviest route, so it remains lazy-loaded until the shell is ready.
const ChatInterface = lazy(() => import('./components/ChatInterface'));
const AgentInterface = lazy(() => import('./components/AgentInterface'));
const PermissionNotice = lazy(() => import('./components/PermissionNotice'));

type NavigateTarget = 'settings' | 'indexing' | 'browser' | 'memory' | 'docs' | 'agent';

// These full-screen routes own the whole viewport, so the chat history drawer
// must neither show nor open while they are active.
function pageHidesSidebar(page: AppPage): boolean {
  return page === 'settings' || page === 'browser' || page === 'agent';
}
type InstallationState = 'checking' | 'new' | 'existing' | 'unknown';

function hasCompletedOnboarding(): boolean {
  try { return localStorage.getItem('tc-onboarding-complete') === 'true'; } catch { return false; }
}

export default function App() {
  const initialRoute = useMemo(() => parseAppRoute(window.location.hash), []);
  const [showOnboarding, setShowOnboarding] = useState(false);
  const [showDeviceSetup, setShowDeviceSetup] = useState(false);
  const [blockedFeature, setBlockedFeature] = useState<'rag' | 'web' | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(() => !pageHidesSidebar(initialRoute.page) && window.matchMedia('(min-width: 1024px)').matches);
  const [page, setPage] = useState<AppPage>(initialRoute.page);
  const [settingsSection, setSettingsSection] = useState<SettingsSection>(initialRoute.settingsSection ?? 'general');
  const [docsSection, setDocsSection] = useState<DocsSection>(initialRoute.docsSection ?? 'intro');
  const [routeChatId, setRouteChatId] = useState<string | undefined>(initialRoute.chatId);
  const [pendingAgentRequest, setPendingAgentRequest] = useState<AgentHandoff | null>(null);
  const [sharedReady, setSharedReady] = useState(false);
  const [installationState, setInstallationState] = useState<InstallationState>('checking');
  const [canManageSystem, setCanManageSystem] = useState(false);
  const [, setDeviceAuthRevision] = useState(0);
  const { isDark } = useTheme();
  const { t } = useI18n();
  const prefersReducedMotion = useReducedMotion();
  const resizeTimerRef = useRef<number>(0);
  const prevPageRef = useRef<AppPage>('chat');
  const lastChatIdRef = useRef<string | undefined>(initialRoute.chatId);
  const [chatAnimKey, setChatAnimKey] = useState(0);
  // Derived, not stored: whatever flips `sidebarOpen`, the drawer can never be
  // visible on a route that hides it.
  const sidebarVisible = sidebarOpen && !pageHidesSidebar(page);
  const closeSidebarOnMobile = useCallback(() => {
    if (!window.matchMedia('(min-width: 1024px)').matches) setSidebarOpen(false);
  }, []);

  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 1024px)');
    const syncSidebar = (event: MediaQueryListEvent) => setSidebarOpen(event.matches && !pageHidesSidebar(page));
    desktop.addEventListener('change', syncSidebar);
    return () => desktop.removeEventListener('change', syncSidebar);
  }, [page]);

  const applyRoute = useCallback((route: AppRoute) => {
    setPage(route.page);
    if (route.settingsSection) setSettingsSection(route.settingsSection);
    if (route.docsSection) setDocsSection(route.docsSection);
    setRouteChatId(route.chatId);
    if (pageHidesSidebar(route.page)) setSidebarOpen(false);
    else closeSidebarOnMobile();
  }, [closeSidebarOnMobile]);

  const navigate = useCallback((route: AppRoute, replace = false) => {
    const nextHash = formatAppRoute(route);
    if (window.location.hash !== nextHash) {
      const url = `${window.location.pathname}${window.location.search}${nextHash}`;
      if (replace) window.history.replaceState(null, '', url);
      else window.history.pushState(null, '', url);
    }
    applyRoute(route);
  }, [applyRoute]);

  // Swipe gesture — context-aware navigation on mobile
  const touchStartX = useRef(0);
  const touchStartY = useRef(0);

  const handleTouchStart = useCallback((e: React.TouchEvent) => {
    const t = e.touches[0];
    touchStartX.current = t.clientX;
    touchStartY.current = t.clientY;
  }, []);

  const handleTouchEnd = useCallback((e: React.TouchEvent) => {
    const t = e.changedTouches[0];
    const dx = t.clientX - touchStartX.current;
    const dy = t.clientY - touchStartY.current;
    // Only react to clearly horizontal swipes
    if (Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.5) return;

    if (dx > 0) {
      // Swipe RIGHT →
      if (page !== 'chat') {
        // In a sub-page → go back to chat with animation
        prevPageRef.current = page;
        setChatAnimKey((k) => k + 1);
        navigate({ page: 'chat', chatId: lastChatIdRef.current });
      } else if (!sidebarOpen) {
        // In chat with sidebar closed → open sidebar
        setSidebarOpen(true);
      }
    } else {
      // Swipe LEFT ←
      if (sidebarOpen) {
        // Sidebar open → close it
        setSidebarOpen(false);
      }
    }
  }, [navigate, page, sidebarOpen]);

  useEffect(() => {
    try { sessionStorage.removeItem('trinaxai-resetting'); } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    const setFullHeight = () => {
      root.style.setProperty('--app-height', `${window.innerHeight}px`);
    };
    setFullHeight();
    // Debounce resize events to avoid excessive style recalculations
    // on mobile devices (e.g., keyboard open/close, orientation change).
    const debouncedResize = () => {
      window.clearTimeout(resizeTimerRef.current);
      resizeTimerRef.current = window.setTimeout(setFullHeight, 150);
    };
    window.addEventListener('resize', debouncedResize);
    return () => {
      window.clearTimeout(resizeTimerRef.current);
      window.removeEventListener('resize', debouncedResize);
    };
  }, []);

  useEffect(() => {
    const syncFromLocation = () => applyRoute(parseAppRoute(window.location.hash));
    window.addEventListener('hashchange', syncFromLocation);
    // pushState navigation is handled synchronously by `navigate`; popstate is
    // required for browser Back/Forward in browsers that omit hashchange.
    window.addEventListener('popstate', syncFromLocation);
    return () => {
      window.removeEventListener('hashchange', syncFromLocation);
      window.removeEventListener('popstate', syncFromLocation);
    };
  }, [applyRoute]);

  useEffect(() => {
    void fetch('/api/network', { cache: 'no-store' })
      .then((response) => response.ok ? response.json() : null)
      .then(async (status) => {
        if (status) {
          setCanManageSystem(status.capabilities?.manageSystem === true);
          setInstallationState(status.existingInstallation === true ? 'existing' : 'new');
          return;
        }
        const health = await fetch('/api/rag/health', { cache: 'no-store' });
        const payload = health.ok ? await health.json() : null;
        setCanManageSystem(payload?.capabilities?.manage_system === true);
        setInstallationState('unknown');
      })
      .catch(() => { setCanManageSystem(false); setInstallationState('unknown'); });
    // Local state is immediately usable. Remote/LAN state syncs in the
    // background so an unavailable RAG service never delays PWA startup.
    setSharedReady(true);
    const stopSharedStateSync = startSharedStateSync();
    const stopDeviceRevocationMonitor = startDeviceRevocationMonitor();
    return () => {
      stopSharedStateSync?.();
      stopDeviceRevocationMonitor?.();
    };
  }, []);

  useEffect(() => {
    if (!sharedReady || installationState === 'checking') return;
    if (hasCompletedOnboarding()) return;
    if (installationState === 'new') {
      setShowDeviceSetup(false);
      setShowOnboarding(true);
    } else {
      setShowOnboarding(false);
      setShowDeviceSetup(true);
    }
  }, [installationState, sharedReady]);

  useEffect(() => onSharedStateUpdated(() => {
    if (hasCompletedOnboarding()) {
      setShowOnboarding(false);
      setShowDeviceSetup(false);
    } else if (installationState !== 'checking') {
      navigate({ page: 'chat', chatId: lastChatIdRef.current }, true);
      closeSidebarOnMobile();
      if (installationState === 'new') {
        setShowDeviceSetup(false);
        setShowOnboarding(true);
      } else {
        setShowOnboarding(false);
        setShowDeviceSetup(true);
      }
    }
  }), [closeSidebarOnMobile, installationState, navigate]);

  useEffect(() => {
    const onPaired = () => {
      setShowDeviceSetup(false);
      setShowOnboarding(false);
      void syncSharedStateOnce(3000, true);
    };
    const onDeviceAuthChanged = () => {
      setDeviceAuthRevision((value) => value + 1);
    };
    window.addEventListener('trinaxai-device-paired', onPaired);
    window.addEventListener('trinaxai-device-auth-changed', onDeviceAuthChanged);
    return () => {
      window.removeEventListener('trinaxai-device-paired', onPaired);
      window.removeEventListener('trinaxai-device-auth-changed', onDeviceAuthChanged);
    };
  }, []);

  useEffect(() => {
    const onAccessRevoked = async () => {
      await wipeRevokedDeviceData();
      navigate({ page: 'chat' }, true);
      closeSidebarOnMobile();
      setShowOnboarding(false);
      setInstallationState('existing');
      setShowDeviceSetup(true);
      // Remount from a pristine origin so mounted history/theme hooks cannot
      // write stale in-memory state back after the wipe.
      window.location.replace(`${window.location.pathname}${window.location.search}`);
    };
    window.addEventListener(DEVICE_ACCESS_REVOKED_EVENT, onAccessRevoked);
    return () => window.removeEventListener(DEVICE_ACCESS_REVOKED_EVENT, onAccessRevoked);
  }, [closeSidebarOnMobile, navigate]);

  const handleOnboardingComplete = useCallback(() => {
    setShowOnboarding(false);
    void syncSharedStateOnce(2500, true);
  }, []);

  const {
    sessions,
    activeSession,
    activeId,
    createSession,
    deleteSession,
    selectSession,
    updateSession,
    setEngine,
    folders,
    createFolder,
    moveSessionToFolder,
    deleteFolder,
  } = useChatHistory();

  // Create the first chat as soon as local state and installation checks are
  // ready. ChatInterface supplies its own short entrance animation.
  useLayoutEffect(() => {
    if (!sharedReady || installationState === 'checking' || showOnboarding || showDeviceSetup) return;
    if (routeChatId) {
      const requested = sessions.find((session) => session.id === routeChatId);
      if (requested && activeId !== requested.id) {
        selectSession(requested.id);
        return;
      }
    }
    if (!activeSession) {
      const created = createSession('ollama', t('newChat'));
      lastChatIdRef.current = created.id;
      if (page === 'chat') navigate({ page: 'chat', chatId: created.id }, true);
    }
  }, [
    activeId,
    activeSession,
    createSession,
    navigate,
    page,
    routeChatId,
    selectSession,
    sessions,
    sharedReady,
    installationState,
    showOnboarding,
    showDeviceSetup,
    t,
  ]);

  useEffect(() => {
    if (!activeId) return;
    lastChatIdRef.current = activeId;
    if (page === 'chat' && routeChatId !== activeId) {
      navigate({ page: 'chat', chatId: activeId }, true);
    }
  }, [activeId, navigate, page, routeChatId]);

  const currentEngine: ChatEngine = activeSession?.engine ?? 'ollama';
  const folderContext = useMemo(() => activeSession?.folderId
    ? sessions
      .filter((session) => !session.temporary && session.folderId === activeSession.folderId && session.id !== activeSession.id)
      .slice(0, 12)
      .map((session: ChatSession) => ({ title: session.title, messages: session.messages }))
    : [], [activeSession?.folderId, activeSession?.id, sessions]);

  const handleEngineChange = useCallback((engine: ChatEngine) => {
    if (engine === 'rag' && !deviceSessionHasScope('read_private')) {
      setBlockedFeature('rag');
      return;
    }
    setEngine(engine);
  }, [setEngine]);

  const handleMessagesChange = useCallback((messages: ChatMessage[]) => {
    updateSession(messages);
  }, [updateSession]);

  const handleWebSearchBlocked = useCallback(() => setBlockedFeature('web'), []);

  const handleMenuToggle = useCallback(() => setSidebarOpen((v) => !v), []);

  const handleCreate = useCallback((engine: ChatEngine) => {
    const created = createSession(engine, t('newChat'));
    navigate({ page: 'chat', chatId: created.id });
    closeSidebarOnMobile();
  }, [closeSidebarOnMobile, createSession, navigate, t]);

  const handleCreateTemporary = useCallback((engine: ChatEngine) => {
    const created = createSession(engine, t('temporaryChat'), undefined, true);
    navigate({ page: 'chat', chatId: created.id });
    closeSidebarOnMobile();
  }, [closeSidebarOnMobile, createSession, navigate, t]);

  const handleNavigate = useCallback((target: NavigateTarget) => {
    closeSidebarOnMobile();
    if (target === 'browser') {
      navigate({ page: 'browser' });
      return;
    }
    if (target === 'agent') {
      navigate({ page: 'agent' });
      return;
    }
    if (target === 'docs') {
      navigate({ page: 'docs', docsSection });
      return;
    }
    navigate({
      page: 'settings',
      settingsSection: target === 'memory' ? 'memory' : target === 'indexing' ? 'indexing' : 'general',
    });
  }, [closeSidebarOnMobile, navigate, docsSection]);

  const handleAgentHandoff = useCallback((handoff: AgentHandoff) => {
    closeSidebarOnMobile();
    setPendingAgentRequest(handoff);
    navigate({ page: 'agent' });
  }, [closeSidebarOnMobile, navigate]);

  const handleAgentRequestConsumed = useCallback((id: string) => {
    setPendingAgentRequest((current) => current?.id === id ? null : current);
  }, []);

  const handleBackToChat = useCallback(() => {
    prevPageRef.current = page;
    setChatAnimKey((k) => k + 1);
    navigate({ page: 'chat', chatId: lastChatIdRef.current });
  }, [navigate, page]);

  const handleSettingsSectionChange = useCallback((section: SettingsSection) => {
    setSettingsSection(section);
    navigate({ page: 'settings', settingsSection: section }, true);
  }, [navigate]);

  const protectedFeature = page === 'browser' && !deviceSessionHasScope('read_private')
    ? 'knowledge'
    : page === 'agent' && !canManageSystem && !deviceSessionHasScope('agent')
      ? 'agent'
      : page === 'settings' && settingsSection === 'indexing' && !canManageSystem && !deviceSessionHasScope('index')
        ? 'index'
        : page === 'settings' && settingsSection === 'memory' && !deviceSessionHasScope('read_private')
        ? 'memory'
        : page === 'settings' && settingsSection === 'stats' && !deviceSessionHasScope('read_private')
          ? 'stats'
          : null;

  const routeTransition = prefersReducedMotion
    ? { duration: 0 }
    : { duration: 0.28, ease: [0.22, 1, 0.36, 1] as const };
  const routeOffset = prefersReducedMotion ? 0 : 36;
  const pageLoading = (
    <div role="status" className={`flex h-full flex-col items-center justify-center gap-3 text-sm ${isDark ? 'text-slate-300' : 'text-slate-600'}`}>
      <img src="/logo-for-ai.webp" alt="" width={36} height={36} className="h-9 w-9 opacity-70 motion-safe:animate-pulse" />
      {t('loading')}
    </div>
  );

  return (
    <div data-app-shell className="app-shell w-full max-w-full min-w-0 overflow-hidden relative transition-colors duration-300">
      {sharedReady && installationState !== 'checking' && !showOnboarding && !showDeviceSetup && <a
        href="#tc-main-content"
        className="skip-link"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById('tc-main-content')?.focus();
        }}
      >
        {t('skipToContent')}
      </a>}
      {/* Keep the shared canvas mounted behind the app shell. */}
      <Background isDark={isDark} />

      {/* First-run surfaces animate out as well as in, so the handoff to the
          main shell reads as a transition instead of a hard swap. */}
      <AnimatePresence>
        {showOnboarding && (
          <Suspense fallback={null}>
            <OnboardingWizard
              onComplete={handleOnboardingComplete}
              canConfigureSystem={canManageSystem}
            />
          </Suspense>
        )}
      </AnimatePresence>
      <AnimatePresence>
        {showDeviceSetup && !showOnboarding && (
          <Suspense fallback={null}>
            <DeviceSetupChoice
              preferExisting={false}
              onNewDevice={async () => {
                await createNewDeviceSession();
                setShowDeviceSetup(false);
                setShowOnboarding(true);
              }}
            />
          </Suspense>
        )}
      </AnimatePresence>
      <AnimatePresence>
        {blockedFeature && (
          <motion.div
            key="permission-notice"
            className="fixed inset-0 z-[70]"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2, ease: 'easeOut' }}
          >
            <Suspense fallback={null}>
              <PermissionNotice feature={blockedFeature} remoteWebSearch={blockedFeature === 'web'} onBack={() => { setEngine('ollama'); setBlockedFeature(null); }} />
            </Suspense>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Main app enters as soon as local state and first-run gates are ready. */}
      {sharedReady && installationState !== 'checking' && !showOnboarding && !showDeviceSetup && (
        <motion.div
          className="relative z-10 flex h-full w-full min-h-0"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.35, ease: 'easeOut' }}
        >
          {/* Keep notices in the drawer's stacking context so navigation stays usable. */}
          <NetworkNotice canManageSystem={canManageSystem} />
          {/* Sidebar */}
          <ErrorBoundary>
            <ChatSidebar
              sessions={sessions.filter((session) => !session.temporary)}
              activeId={activeId}
              isOpen={sidebarVisible}
              onToggle={() => setSidebarOpen((v) => !v)}
              onSelect={(id) => {
                selectSession(id);
                navigate({ page: 'chat', chatId: id });
                closeSidebarOnMobile();
              }}
              onDelete={deleteSession}
              onCreate={handleCreate}
              onCreateTemporary={handleCreateTemporary}
              onSettings={() => { navigate({ page: 'settings', settingsSection: 'general' }); closeSidebarOnMobile(); }}
              onBrowser={() => { navigate({ page: 'browser' }); closeSidebarOnMobile(); }}
              engine={currentEngine}
              folders={folders}
              onCreateFolder={createFolder}
              onMoveToFolder={moveSessionToFolder}
              onDeleteFolder={deleteFolder}
            />
          </ErrorBoundary>

          {/* Main Area */}
          <main
            id="tc-main-content"
            tabIndex={-1}
            // The sidebar overlays on mobile and docks beside the main column on desktop.
            className={`relative min-w-0 min-h-0 h-full flex-1 basis-0 overflow-hidden transition-[margin] duration-200 ${sidebarVisible ? 'lg:ml-[280px]' : ''}`}
            onTouchStart={handleTouchStart}
            onTouchEnd={handleTouchEnd}
          >
            <ErrorBoundary>
              <AnimatePresence mode="wait" initial={false}>
                {activeSession && page === 'chat' ? (
                  <motion.div
                    key={`chat-${chatAnimKey}`}
                    data-route-screen="chat"
                    className="h-full"
                    initial={prevPageRef.current !== 'chat' ? { x: -routeOffset, opacity: 0 } : false}
                    animate={{ x: 0, opacity: 1 }}
                    exit={{ x: -routeOffset, opacity: 0 }}
                    transition={routeTransition}
                    onAnimationComplete={() => { prevPageRef.current = 'chat'; }}
                  >
                    <Suspense fallback={pageLoading}>
                      <ChatInterface
                        key={activeSession.id}
                        messages={activeSession.messages}
                        engine={currentEngine}
                        temporary={Boolean(activeSession.temporary)}
                        onMessagesChange={handleMessagesChange}
                        onEngineChange={handleEngineChange}
                        onMenuToggle={handleMenuToggle}
                        menuOpen={sidebarOpen}
                        onNavigate={handleNavigate}
                        onAgentHandoff={handleAgentHandoff}
                        onWebSearchBlocked={handleWebSearchBlocked}
                        folderContext={folderContext}
                      />
                    </Suspense>
                  </motion.div>
                ) : page === 'chat' ? (
                  <motion.div
                    key={`chat-empty-${chatAnimKey}`}
                    data-route-screen="chat"
                    className="h-full"
                    initial={prevPageRef.current !== 'chat' ? { x: -routeOffset, opacity: 0 } : false}
                    animate={{ x: 0, opacity: 1 }}
                    exit={{ x: -routeOffset, opacity: 0 }}
                    transition={routeTransition}
                  >
                    {/* Menu button when no active chat */}
                    {!sidebarOpen && (
                      <button
                        onClick={() => setSidebarOpen(true)}
                        className={`fixed right-3 z-20 min-h-11 min-w-11 rounded-xl p-2.5
                                   border transition-colors ${
                                     isDark
                                       ? 'bg-black/60 border-white/[0.08] text-white/60 hover:text-white hover:border-white/[0.15]'
                                       : 'bg-white/80 border-gray-200 text-gray-500 hover:text-gray-800 hover:border-gray-300'
                                   }`}
                        style={{ top: 'calc(env(safe-area-inset-top, 0px) + 0.75rem)' }}
                        aria-label={t('openMenu')}
                      >
                        <svg width="20" height="20" viewBox="0 0 20 20" fill="none">
                          <path d="M3 5h14M3 10h14M3 15h14" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
                        </svg>
                      </button>
                    )}
                    <div className={`flex flex-col items-center justify-center h-full gap-6 px-6 ${
                      isDark ? 'text-white/30' : 'text-gray-400'
                    }`}>
                      <img
                        src="/logo.webp"
                        alt="TrinaxAI"
                        className="w-16 h-16 opacity-30"
                        width={64}
                        height={64}
                        draggable={false}
                      />
                      <p className="text-sm tracking-wide text-center">
                        {t('selectOrCreateChat')}
                      </p>
                      <button
                        onClick={() => handleCreate('ollama')}
                        className="flex items-center gap-2 px-5 py-2.5 rounded-xl
                                   border border-[#006bbd]/40 text-[#006bbd] text-sm font-medium
                                   hover:bg-[#006bbd]/10 transition-colors"
                      >
                        + {t('newChat')}
                      </button>
                    </div>
                  </motion.div>
                ) : (
                  <motion.div
                    key={page}
                    data-route-screen={page}
                    className="absolute inset-0 z-30 min-h-0"
                    initial={{ x: routeOffset, opacity: 0 }}
                    animate={{ x: 0, opacity: 1 }}
                    exit={{ x: routeOffset, opacity: 0 }}
                    transition={routeTransition}
                  >
                    {protectedFeature ? (
                      <Suspense fallback={null}>
                        <PermissionNotice feature={protectedFeature} onBack={handleBackToChat} />
                      </Suspense>
                    ) : page === 'settings' ? (
                      <Suspense fallback={pageLoading}>
                        <Settings
                          key="settings"
                          onBack={handleBackToChat}
                          onOpenDocs={() => navigate({ page: 'docs', docsSection })}
                          initialSection={settingsSection}
                          onSectionChange={handleSettingsSectionChange}
                          canManageSystem={canManageSystem}
                        />
                      </Suspense>
                    ) : page === 'docs' ? (
                      <Suspense fallback={pageLoading}>
                        <Docs
                          key="docs"
                          onBack={handleBackToChat}
                          initialSection={docsSection}
                          onSectionChange={(section) => navigate({ page: 'docs', docsSection: section })}
                        />
                      </Suspense>
                    ) : page === 'browser' ? (
                      <Suspense fallback={pageLoading}>
                        <KnowledgeBrowser onBack={handleBackToChat} canManageSystem={canManageSystem} />
                      </Suspense>
                    ) : page === 'agent' ? (
                      <Suspense fallback={pageLoading}>
                        <AgentInterface
                          key="agent"
                          onBack={handleBackToChat}
                          initialRequest={pendingAgentRequest}
                          onRequestConsumed={handleAgentRequestConsumed}
                        />
                      </Suspense>
                    ) : null}
                  </motion.div>
                )}
              </AnimatePresence>
            </ErrorBoundary>
          </main>
        </motion.div>
      )}
    </div>
  );
}
