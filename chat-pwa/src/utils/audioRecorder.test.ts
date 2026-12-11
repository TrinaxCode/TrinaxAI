import { expect, it, vi } from 'vitest';

import { releaseAudioCapture, startAudioRecorder, unlockAudioCapture } from './audioRecorder';

it('releases the microphone when recorder initialization fails', async () => {
  const trackStop = vi.fn();
  vi.stubGlobal('MediaRecorder', class {
    static isTypeSupported = () => true;
    constructor() { throw new Error('recorder failed'); }
  });
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: trackStop }] }) },
  });

  await expect(startAudioRecorder({ onSilence: vi.fn(), onError: vi.fn() })).rejects.toThrow('recorder failed');

  expect(trackStop).toHaveBeenCalledOnce();
  vi.unstubAllGlobals();
});

it('does not let a newer start inherit a superseded pending recorder', async () => {
  const firstTrackStop = vi.fn();
  const secondTrackStop = vi.fn();
  const stream = (stop: () => void) => ({
    getTracks: () => [{
      kind: 'audio',
      stop,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }],
  });
  let resolveFirst: (value: ReturnType<typeof stream>) => void = () => {};
  const getUserMedia = vi.fn()
    .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
    .mockResolvedValueOnce(stream(secondTrackStop));
  vi.stubGlobal('MediaRecorder', class {
    static isTypeSupported = () => true;
    ondataavailable = () => {};
    onstop = () => {};
    onerror = () => {};
    onstart = () => {};
    start() { this.onstart(); }
    stop() {}
  });
  vi.stubGlobal('AudioContext', class {
    createMediaStreamSource = () => ({ connect: vi.fn() });
    createAnalyser = () => ({ fftSize: 0, smoothingTimeConstant: 0, getByteTimeDomainData: vi.fn() });
    close = vi.fn().mockResolvedValue(undefined);
  });
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia },
  });
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1));
  vi.stubGlobal('cancelAnimationFrame', vi.fn());

  const first = startAudioRecorder({ onSilence: vi.fn(), onError: vi.fn() });
  const second = startAudioRecorder({ onSilence: vi.fn(), onError: vi.fn() });
  const secondRecorder = await second;
  resolveFirst(stream(firstTrackStop));
  const firstRecorder = await first;

  firstRecorder.cancel();
  expect(getUserMedia).toHaveBeenCalledTimes(2);
  expect(firstTrackStop).toHaveBeenCalledOnce();
  expect(secondTrackStop).not.toHaveBeenCalled();

  secondRecorder.cancel();
  expect(secondTrackStop).toHaveBeenCalledOnce();
  vi.unstubAllGlobals();
});

it('releases the microphone when recorder start fails', async () => {
  const trackStop = vi.fn();
  const contextClose = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal('MediaRecorder', class {
    static isTypeSupported = () => true;
    ondataavailable = () => {};
    onstop = () => {};
    onerror = () => {};
    onstart = () => {};
    start() { throw new Error('start failed'); }
  });
  vi.stubGlobal('AudioContext', class {
    createMediaStreamSource = () => ({ connect: vi.fn() });
    createAnalyser = () => ({ fftSize: 0, smoothingTimeConstant: 0, getByteTimeDomainData: vi.fn() });
    close = contextClose;
  });
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue({
      getTracks: () => [{ kind: 'audio', stop: trackStop, addEventListener: vi.fn(), removeEventListener: vi.fn() }],
    }) },
  });

  await expect(startAudioRecorder({ onSilence: vi.fn(), onError: vi.fn() })).rejects.toThrow('start failed');

  expect(trackStop).toHaveBeenCalledOnce();
  expect(contextClose).toHaveBeenCalledOnce();
  vi.unstubAllGlobals();
});

it('does not transcribe after a recorder error', async () => {
  let mediaRecorder: { onerror: () => void; onstop: () => void } | undefined;
  vi.stubGlobal('MediaRecorder', class {
    static isTypeSupported = () => true;
    ondataavailable = () => {};
    onstop = () => {};
    onerror = () => {};
    onstart = () => {};
    constructor() { mediaRecorder = this; }
    start() { this.onstart(); }
    stop() { this.onstop(); }
  });
  vi.stubGlobal('AudioContext', class {
    createMediaStreamSource = () => ({ connect: vi.fn() });
    createAnalyser = () => ({ fftSize: 0, smoothingTimeConstant: 0, getByteTimeDomainData: vi.fn() });
    close = vi.fn().mockResolvedValue(undefined);
  });
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: vi.fn() }] }) },
  });
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1));
  vi.stubGlobal('cancelAnimationFrame', vi.fn());
  const onSilence = vi.fn();
  const onError = vi.fn();

  await startAudioRecorder({ onSilence, onError });
  mediaRecorder?.onerror();
  mediaRecorder?.onstop();

  expect(onError).toHaveBeenCalledOnce();
  expect(onSilence).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
});

it('releases the microphone without transcribing when cancelled', async () => {
  const trackStop = vi.fn();
  vi.stubGlobal('MediaRecorder', class {
    static isTypeSupported = () => true;
    ondataavailable = () => {};
    onstop = () => {};
    onerror = () => {};
    onstart = () => {};
    start() { this.onstart(); }
    stop() { this.onstop(); }
  });
  vi.stubGlobal('AudioContext', class {
    createMediaStreamSource = () => ({ connect: vi.fn() });
    createAnalyser = () => ({ fftSize: 0, smoothingTimeConstant: 0, getByteTimeDomainData: vi.fn() });
    close = vi.fn().mockResolvedValue(undefined);
  });
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: trackStop }] }) },
  });
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1));
  vi.stubGlobal('cancelAnimationFrame', vi.fn());
  const onSilence = vi.fn();

  const recorder = await startAudioRecorder({ onSilence, onError: vi.fn() });
  recorder.cancel();

  expect(trackStop).toHaveBeenCalledOnce();
  expect(onSilence).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
});

it('keeps listening during initial silence', async () => {
  const stop = vi.fn();
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal('MediaRecorder', class {
    static isTypeSupported = () => true;
    ondataavailable = () => {};
    onstop = () => {};
    onerror = () => {};
    onstart = () => {};
    start() { this.onstart(); }
    stop() { stop(); this.onstop(); }
  });
  vi.stubGlobal('AudioContext', class {
    createMediaStreamSource = () => ({ connect: vi.fn() });
    createAnalyser = () => ({
      fftSize: 0,
      smoothingTimeConstant: 0,
      getByteTimeDomainData: (data: Uint8Array) => data.fill(128),
    });
    close = vi.fn().mockResolvedValue(undefined);
  });
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ kind: 'audio', stop: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn() }] }) },
  });
  vi.stubGlobal('requestAnimationFrame', vi.fn((callback: FrameRequestCallback) => { frames.push(callback); return frames.length; }));
  vi.stubGlobal('cancelAnimationFrame', vi.fn());
  vi.spyOn(Date, 'now').mockReturnValueOnce(0).mockReturnValue(10_000);

  const recorder = await startAudioRecorder({ onSilence: vi.fn(), onError: vi.fn() }, 2200);
  frames[0](10_000);

  expect(stop).not.toHaveBeenCalled();
  recorder.cancel();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it('stops once at the maximum duration and ignores late recorder events', async () => {
  vi.useFakeTimers();
  const trackStop = vi.fn();
  const contextClose = vi.fn().mockResolvedValue(undefined);
  const recorderStop = vi.fn();
  let mediaRecorder: { onerror: () => void; onstop: () => void } | undefined;
  vi.stubGlobal('MediaRecorder', class {
    static isTypeSupported = () => true;
    ondataavailable = () => {};
    onstop = () => {};
    onerror = () => {};
    onstart = () => {};
    constructor() { mediaRecorder = this; }
    start() { this.onstart(); }
    stop() { recorderStop(); }
  });
  vi.stubGlobal('AudioContext', class {
    createMediaStreamSource = () => ({ connect: vi.fn() });
    createAnalyser = () => ({ fftSize: 0, smoothingTimeConstant: 0, getByteTimeDomainData: vi.fn() });
    close = contextClose;
  });
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue({
      getTracks: () => [{ kind: 'audio', stop: trackStop, addEventListener: vi.fn(), removeEventListener: vi.fn() }],
    }) },
  });
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1));
  vi.stubGlobal('cancelAnimationFrame', vi.fn());
  const onSilence = vi.fn();
  const onError = vi.fn();

  const recorder = await startAudioRecorder({ onSilence, onError }, 1500, 0.015, 1000);
  vi.advanceTimersByTime(1000);

  expect(recorderStop).toHaveBeenCalledOnce();
  mediaRecorder?.onstop();
  mediaRecorder?.onerror();
  mediaRecorder?.onstop();
  recorder.stop();
  recorder.cancel();

  expect(onSilence).toHaveBeenCalledOnce();
  expect(onError).not.toHaveBeenCalled();
  expect(trackStop).toHaveBeenCalledOnce();
  expect(contextClose).toHaveBeenCalledOnce();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function stubRecorderEnvironment(context: { state: string; resume: () => Promise<void> }) {
  const stop = vi.fn();
  const getUserMedia = vi.fn().mockResolvedValue({
    getTracks: () => [{ kind: 'audio', stop, addEventListener: vi.fn(), removeEventListener: vi.fn() }],
  });
  vi.stubGlobal('MediaRecorder', class {
    static isTypeSupported = () => true;
    ondataavailable = () => {};
    onstop = () => {};
    onerror = () => {};
    onstart = () => {};
    start() { this.onstart(); }
    stop() { this.onstop(); }
  });
  vi.stubGlobal('AudioContext', class {
    state = context.state;
    resume = context.resume;
    createMediaStreamSource = () => ({ connect: vi.fn() });
    createAnalyser = () => ({ fftSize: 0, smoothingTimeConstant: 0, getByteTimeDomainData: vi.fn() });
    close = vi.fn().mockResolvedValue(undefined);
  });
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia } });
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1));
  vi.stubGlobal('cancelAnimationFrame', vi.fn());
  return { getUserMedia, stop };
}

it('asks the browser for echo cancellation so a call does not hear its own speakers', async () => {
  const { getUserMedia } = stubRecorderEnvironment({ state: 'running', resume: vi.fn() });
  const recorder = await startAudioRecorder({ onSilence: vi.fn(), onError: vi.fn() });
  expect(getUserMedia).toHaveBeenCalledWith({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  recorder.cancel();
  vi.unstubAllGlobals();
});

it('starts recording even when Safari never resumes the audio context, and cuts the turn short', async () => {
  vi.useFakeTimers();
  const onSilence = vi.fn();
  stubRecorderEnvironment({ state: 'suspended', resume: () => new Promise<void>(() => {}) });
  const started = startAudioRecorder({ onSilence, onError: vi.fn() });
  await vi.advanceTimersByTimeAsync(1_600);
  await started;
  // Without silence detection the recorder must still end the turn on its own.
  await vi.advanceTimersByTimeAsync(8_100);
  expect(onSilence).toHaveBeenCalledOnce();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('reuses the audio context unlocked by the call gesture so later turns keep silence detection (Safari)', async () => {
  vi.useFakeTimers();
  const contexts: { state: string; resume: ReturnType<typeof vi.fn>; close: ReturnType<typeof vi.fn> }[] = [];
  stubRecorderEnvironment({ state: 'suspended', resume: () => new Promise<void>(() => {}) });
  vi.stubGlobal('AudioContext', class {
    // Safari: a context created outside a user gesture stays suspended forever.
    state = 'suspended';
    resume = vi.fn(() => { this.state = 'running'; return Promise.resolve(); });
    close = vi.fn().mockResolvedValue(undefined);
    createMediaStreamSource = () => ({ connect: vi.fn(), disconnect: vi.fn() });
    createAnalyser = () => ({ fftSize: 0, smoothingTimeConstant: 0, getByteTimeDomainData: vi.fn(), disconnect: vi.fn() });
    constructor() { contexts.push(this); }
  });
  const onSilence = vi.fn();
  try {
    unlockAudioCapture();
    expect(contexts).toHaveLength(1);
    expect(contexts[0].resume).toHaveBeenCalledOnce();

    const first = await startAudioRecorder({ onSilence: vi.fn(), onError: vi.fn() });
    first.cancel();
    await startAudioRecorder({ onSilence, onError: vi.fn() });

    expect(contexts).toHaveLength(1);
    expect(contexts[0].close).not.toHaveBeenCalled();
    // A running context keeps the full turn length instead of the 8 s unmonitored cap.
    await vi.advanceTimersByTimeAsync(8_100);
    expect(onSilence).not.toHaveBeenCalled();

    releaseAudioCapture();
    expect(contexts[0].close).toHaveBeenCalledOnce();
  } finally {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  }
});

it('records Safari audio as audio/mp4 when WebM is not supported', async () => {
  const options: unknown[] = [];
  stubRecorderEnvironment({ state: 'running', resume: vi.fn() });
  vi.stubGlobal('MediaRecorder', class {
    static isTypeSupported = (type: string) => type === 'audio/mp4';
    mimeType = 'audio/mp4';
    ondataavailable: (event: { data: Blob }) => void = () => {};
    onstop = () => {};
    onerror = () => {};
    onstart = () => {};
    constructor(_stream: unknown, option?: unknown) { options.push(option); }
    start() { this.onstart(); }
    stop() {
      this.ondataavailable({ data: new Blob(['aac'], { type: 'audio/mp4' }) });
      this.onstop();
    }
  });
  const onSilence = vi.fn();
  try {
    const recorder = await startAudioRecorder({ onSilence, onError: vi.fn() });
    recorder.stop();

    expect(options).toEqual([{ mimeType: 'audio/mp4' }]);
    expect(onSilence).toHaveBeenCalledOnce();
    expect(onSilence.mock.calls[0][0]).toMatchObject({ type: 'audio/mp4', size: 3 });
  } finally {
    vi.unstubAllGlobals();
  }
});
