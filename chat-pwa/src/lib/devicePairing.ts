import { APP_CONFIG } from './config';
import { apiErrorFromPayload } from './api';
import {
  BASE_DEVICE_SCOPES,
  DEVICE_TOKEN_STORAGE_KEY,
  GRANTABLE_DEVICE_SCOPES,
  clearRevokedDeviceSession,
  clearLegacyDeviceToken,
  isLocalHostBrowser,
  setDeviceSessionScopes,
  systemRequestHeaders,
} from './authHeaders';

export type PairedDevice = {
  id: string;
  name: string;
  scopes: string[];
  created_at: number;
  last_seen_at: number | null;
  expires_at: number | null;
  revoked_at: number | null;
};

export type PairingCode = {
  code: string;
  expires_at: number;
  scopes: string[];
};

/** Read a pre-cookie bearer only for the explicit /me compatibility path. */
function legacyDeviceToken(): string {
  try {
    return (localStorage.getItem(DEVICE_TOKEN_STORAGE_KEY)
      || sessionStorage.getItem(DEVICE_TOKEN_STORAGE_KEY))?.trim() || '';
  }
  catch { return ''; }
}

function hasPersistedDeviceSession(): boolean {
  try {
    return localStorage.getItem('tc-onboarding-complete') === 'true';
  } catch {
    return false;
  }
}

function hasStoredDeviceScopes(): boolean {
  try {
    const parsed = JSON.parse(sessionStorage.getItem('trinaxai-device-scopes') || '[]');
    return Array.isArray(parsed)
      && parsed.some((scope) => typeof scope === 'string' && (GRANTABLE_DEVICE_SCOPES as readonly string[]).includes(scope));
  } catch {
    return false;
  }
}

function hasDeviceCredential(): boolean {
  return Boolean(legacyDeviceToken()) || hasStoredDeviceScopes();
}

function pairingFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  return fetch(input, { ...init, credentials: 'include' });
}

let revocationMonitorStarted = false;
let revocationMonitorCleanup: (() => void) | null = null;
const REVOCATION_RETRY_DELAY_MS = 30_000;
const REVOCATION_MAX_RETRY_DELAY_MS = 5 * 60_000;

/** Check on lifecycle events and retry slowly while the paired app is open. */
export function startDeviceRevocationMonitor(): () => void {
  if (revocationMonitorStarted) return revocationMonitorCleanup ?? (() => undefined);
  revocationMonitorStarted = true;
  let retryDelay = REVOCATION_RETRY_DELAY_MS;
  let retryTimer: number | undefined;
  let requestInFlight = false;
  let active = true;

  // Paired devices authenticate via a persistent HttpOnly cookie while granted
  // scopes live only in sessionStorage. On a new tab or PWA reopen, probe
  // /v1/pairing/me on non-loopback origins to restore scopes or wipe revoked data.
  let needsInitialProbe = !isLocalHostBrowser();
  const hasKnownSession = () => hasDeviceCredential() || hasPersistedDeviceSession();

  const scheduleRetry = () => {
    window.clearTimeout(retryTimer);
    retryTimer = undefined;
    if (active && !document.hidden && navigator.onLine !== false && hasKnownSession() && !isLocalHostBrowser()) {
      retryTimer = window.setTimeout(check, retryDelay);
    }
  };

  const check = () => {
    // The localhost origin is the privileged host UI, not a paired device.
    // Never send a stale device credential to its own pairing endpoint.
    if (
      !active
      || isLocalHostBrowser()
      || document.hidden
      || navigator.onLine === false
      || (!hasKnownSession() && !needsInitialProbe)
      || requestInFlight
    ) return;
    requestInFlight = true;
    const initialProbe = needsInitialProbe;
    void getCurrentPairedDevice()
      .then(() => {
        needsInitialProbe = false;
        retryDelay = REVOCATION_RETRY_DELAY_MS;
      })
      .catch(() => {
        if (initialProbe && !hasKnownSession()) needsInitialProbe = false;
        retryDelay = Math.min(REVOCATION_MAX_RETRY_DELAY_MS, retryDelay * 2);
      })
      .finally(() => {
        requestInFlight = false;
        scheduleRetry();
      });
  };

  const onWake = () => {
    window.clearTimeout(retryTimer);
    retryTimer = undefined;
    if (document.hidden) return;
    retryDelay = REVOCATION_RETRY_DELAY_MS;
    check();
  };

  check();
  document.addEventListener('visibilitychange', onWake);
  window.addEventListener('focus', onWake);
  window.addEventListener('online', onWake);
  window.addEventListener('trinaxai-device-auth-changed', onWake);
  revocationMonitorCleanup = () => {
    active = false;
    window.clearTimeout(retryTimer);
    document.removeEventListener('visibilitychange', onWake);
    window.removeEventListener('focus', onWake);
    window.removeEventListener('online', onWake);
    window.removeEventListener('trinaxai-device-auth-changed', onWake);
    revocationMonitorStarted = false;
    revocationMonitorCleanup = null;
  };
  return revocationMonitorCleanup;
}

/** Keep only permissions the host is allowed to grant, in a stable order. */
function grantableScopes(scopes: readonly string[]): string[] {
  return GRANTABLE_DEVICE_SCOPES.filter((scope) => scopes.includes(scope));
}

/** Generate a one-time code from the local host PWA. */
export async function createPairingCode(scopes: readonly string[] = BASE_DEVICE_SCOPES): Promise<PairingCode> {
  const granted = grantableScopes(scopes);
  if (!granted.length) throw new Error('Choose at least one permission for the new device.');
  const response = await pairingFetch(`${APP_CONFIG.ragBase}/v1/pairing/start`, {
    method: 'POST',
    headers: systemRequestHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ scopes: granted, ttl_seconds: 300 }),
  });
  const payload = await responseJson(response);
  if (typeof payload.code !== 'string') throw new Error('Pairing code was not generated.');
  return {
    code: payload.code,
    expires_at: Number(payload.expires_at || 0),
    scopes: Array.isArray(payload.scopes) ? payload.scopes.map(String) : [],
  };
}

/** The local host can inventory and revoke every authorized device. */
export async function listPairedDevices(): Promise<PairedDevice[]> {
  const response = await pairingFetch(`${APP_CONFIG.ragBase}/v1/pairing/devices`, {
    headers: systemRequestHeaders(),
  });
  const payload = await responseJson(response);
  return Array.isArray(payload.devices) ? payload.devices as PairedDevice[] : [];
}

/** Replace one device's permissions. Only the localhost host may call this. */
export async function updatePairedDeviceScopes(deviceId: string, scopes: readonly string[]): Promise<PairedDevice> {
  const granted = grantableScopes(scopes);
  if (!granted.length) throw new Error('Choose at least one permission for the device.');
  const response = await pairingFetch(`${APP_CONFIG.ragBase}/v1/pairing/devices/${encodeURIComponent(deviceId)}`, {
    method: 'PATCH',
    headers: systemRequestHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ scopes: granted }),
  });
  const payload = await responseJson(response);
  if (!payload.device) throw new Error('Permission update did not return the device.');
  return payload.device as PairedDevice;
}

export async function revokePairedDevice(deviceId: string): Promise<void> {
  const response = await pairingFetch(`${APP_CONFIG.ragBase}/v1/pairing/devices/${encodeURIComponent(deviceId)}`, {
    method: 'DELETE',
    headers: systemRequestHeaders(),
  });
  await responseJson(response);
}

async function responseJson(response: Response): Promise<Record<string, unknown>> {
  const payload = await response.json().catch(() => ({})) as Record<string, unknown>;
  if (!response.ok) throw apiErrorFromPayload(response.status, payload);
  return payload;
}

export async function claimDevice(code: string, deviceName: string): Promise<PairedDevice> {
  const response = await pairingFetch(`${APP_CONFIG.ragBase}/v1/pairing/claim`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code, device_name: deviceName }),
  });
  const payload = await responseJson(response);
  if (!payload.device) throw new Error('Pairing response did not include device metadata.');
  const device = payload.device as PairedDevice;
  clearLegacyDeviceToken();
  setDeviceSessionScopes(device.scopes);
  window.dispatchEvent(new Event('trinaxai-device-auth-changed'));
  return device;
}

export async function createNewDeviceSession(deviceName = 'New device'): Promise<PairedDevice> {
  const response = await pairingFetch(`${APP_CONFIG.ragBase}/v1/pairing/new-device`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ device_name: deviceName }),
  });
  const payload = await responseJson(response);
  if (!payload.device) throw new Error('New-device response did not include device metadata.');
  const device = payload.device as PairedDevice;
  clearLegacyDeviceToken();
  setDeviceSessionScopes(device.scopes);
  window.dispatchEvent(new Event('trinaxai-device-auth-changed'));
  return device;
}

export async function getCurrentPairedDevice(): Promise<PairedDevice | null> {
  const token = legacyDeviceToken();
  const hadSession = hasDeviceCredential() || hasPersistedDeviceSession();
  const response = await pairingFetch(`${APP_CONFIG.ragBase}/v1/pairing/me`, {
    headers: token ? { 'X-TrinaxAI-Device-Token': token } : undefined,
  });
  if (response.status === 403) {
    clearRevokedDeviceSession(Boolean(token) || hadSession);
    return null;
  }
  const payload = await responseJson(response);
  const device = payload.device as PairedDevice;
  // Transparently migrate a legacy header into the HttpOnly cookie set by /me.
  if (token) clearLegacyDeviceToken();
  setDeviceSessionScopes(device.scopes);
  window.dispatchEvent(new Event('trinaxai-device-auth-changed'));
  return device;
}

export async function revokeCurrentPairedDevice(): Promise<void> {
  const token = legacyDeviceToken();
  const hadSession = hasDeviceCredential();
  const response = await pairingFetch(`${APP_CONFIG.ragBase}/v1/pairing/me`, {
    method: 'DELETE',
    headers: token ? { 'X-TrinaxAI-Device-Token': token } : undefined,
  });
  if (response.status === 403) {
    clearRevokedDeviceSession(Boolean(token) || hadSession);
    throw apiErrorFromPayload(response.status, await response.json().catch(() => ({})));
  }
  await responseJson(response);
  clearRevokedDeviceSession(true);
}
