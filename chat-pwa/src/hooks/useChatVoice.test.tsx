import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const voice = vi.hoisted(() => ({
  detectBackendVoice: vi.fn(() => false),
  detectSpeechRecognition: vi.fn(() => false),
  detectSpeechSynthesis: vi.fn(() => false),
  shouldStopBackendVoice: vi.fn((retries: number) => retries >= 3),
  speakBackend: vi.fn(async ({ onEnded }: { onEnded?: () => void }) => { onEnded?.(); return undefined; }),
  stopBackendSpeech: vi.fn(),
  takeSpeechChunk: vi.fn((text: string, force = false) => ({ chunk: force ? text.trim() : '', remainder: force ? '' : text.trim() })),
  transcribeAudio: vi.fn(),
  unlockBackendAudio: vi.fn(),
  releaseBackendAudio: vi.fn(),
}));
const recorder = vi.hoisted(() => ({ startAudioRecorder: vi.fn(), unlockAudioCapture: vi.fn(), releaseAudioCapture: vi.fn() }));
const audio = vi.hoisted(() => ({ play: vi.fn() }));

// Pure helpers (voice ranking, text cleaning) stay real; only browser and network entry points are stubbed.
vi.mock('../services/voice', async (importOriginal) => ({ ...await importOriginal<typeof import('../services/voice')>(), ...voice }));
vi.mock('../utils/audioRecorder', () => recorder);
vi.mock('../services/audioManager', () => ({ audioManager: audio }));

import { useChatVoice } from './useChatVoice';
import { VoiceSttUnavailableError } from '../services/voice';

const t = (key: string) => key;

function options(overrides: Partial<Parameters<typeof useChatVoice>[0]> = {}) {
  const input = document.createElement('textarea');
  const setInput = vi.fn();
  return {
    inputRef: { current: input },
    setInput,
    sendTextRef: { current: vi.fn(async () => undefined) },
    streaming: false,
    t,
    toast: { toast: vi.fn() },
    voiceLang: 'en-US',
    ...overrides,
  };
}

class FakeRecognition {
  static instances: FakeRecognition[] = [];
  lang = '';
  interimResults = false;
  continuous = false;
  onresult: ((event: any) => void) | null = null;
  onend: (() => void) | null = null;
  onerror: ((event: any) => void) | null = null;
  onstart: (() => void) | null = null;
  abort = vi.fn();
  stop = vi.fn(() => this.onend?.());
  start = vi.fn(() => this.onstart?.());
  constructor() { FakeRecognition.instances.push(this); }
}

class FakeUtterance {
  text: string;
  lang = '';
  rate = 1;
  pitch = 1;
  volume = 1;
  voice: unknown;
  onend: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(text: string) { this.text = text; }
}

describe('chat voice hook', () => {
  beforeEach(() => {
    voice.detectBackendVoice.mockReturnValue(false);
    voice.detectSpeechRecognition.mockReturnValue(false);
    voice.detectSpeechSynthesis.mockReturnValue(false);
    voice.speakBackend.mockClear();
    voice.stopBackendSpeech.mockClear();
    voice.transcribeAudio.mockReset();
    recorder.startAudioRecorder.mockReset();
    recorder.unlockAudioCapture.mockClear();
    recorder.releaseAudioCapture.mockClear();
    voice.unlockBackendAudio.mockClear();
    voice.releaseBackendAudio.mockClear();
    audio.play.mockClear();
    FakeRecognition.instances = [];
    delete (window as any).SpeechRecognition;
    delete (window as any).webkitSpeechRecognition;
    delete (window as any).speechSynthesis;
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: false });
  });

  it('reports unsupported and insecure contexts, then runs browser dictation and call mode', async () => {
    const opts = options();
    const { result, rerender } = renderHook((props) => useChatVoice(props), { initialProps: opts });
    act(() => result.current.startDictation());
    expect(opts.toast.toast).toHaveBeenCalledWith('voiceRecognitionUnsupported', 'warning');

    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    Object.defineProperty(window, 'SpeechRecognition', { configurable: true, value: FakeRecognition });
    voice.detectSpeechRecognition.mockReturnValue(true);
    rerender(opts);
    act(() => result.current.startDictation());
    const recognition = FakeRecognition.instances[0];
    expect(result.current.listening).toBe(true);
    recognition.onresult?.({ resultIndex: 0, results: [[{ transcript: 'hello' , }]] });
    recognition.onend?.();
    expect(opts.setInput).toHaveBeenCalledWith(expect.any(String));
    act(() => result.current.stopDictation());
    expect(audio.play).toHaveBeenCalledWith('stt-off');

    act(() => result.current.startCall());
    expect(result.current.callMode).toBe(true);
    act(() => result.current.stopVoice());
    expect(result.current.callMode).toBe(false);
  });

  it('handles recognition errors, speech pause restarts, and streaming guards', async () => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    Object.defineProperty(window, 'SpeechRecognition', { configurable: true, value: FakeRecognition });
    voice.detectSpeechRecognition.mockReturnValue(true);
    const opts = options();
    const { result } = renderHook(() => useChatVoice(opts));
    act(() => result.current.startDictation());
    const recognition = FakeRecognition.instances[0];
    recognition.onerror?.({ error: 'not-allowed' });
    expect(opts.toast.toast).toHaveBeenCalledWith('voiceMicPermissionDenied', 'error');
    act(() => result.current.startDictation());
    FakeRecognition.instances.at(-1)?.onerror?.({ error: 'no-speech' });
    vi.useFakeTimers();
    act(() => FakeRecognition.instances.at(-1)?.onend?.());
    await act(async () => { await vi.advanceTimersByTimeAsync(700); });
    vi.useRealTimers();

    const streaming = options({ streaming: true });
    const streamHook = renderHook(() => useChatVoice(streaming));
    act(() => streamHook.result.current.startDictation());
    expect(streaming.sendTextRef.current).not.toHaveBeenCalled();
  });

  it('speaks browser responses, toggles active speech, and flushes streamed TTS', async () => {
    const synthesis = {
      speaking: false,
      pending: false,
      getVoices: vi.fn(() => [{ lang: 'en-US' }]),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      resume: vi.fn(),
      cancel: vi.fn(),
      speak: vi.fn((utterance: FakeUtterance) => {
        synthesis.speaking = true;
        queueMicrotask(() => { synthesis.speaking = false; utterance.onend?.(); });
      }),
    };
    Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: synthesis });
    Object.defineProperty(window, 'SpeechSynthesisUtterance', { configurable: true, value: FakeUtterance });
    voice.detectSpeechSynthesis.mockReturnValue(true);
    const opts = options();
    const { result } = renderHook(() => useChatVoice(opts));
    act(() => result.current.speak('Hello `code` and [link](https://example.test)', vi.fn(), 'answer-1'));
    await waitFor(() => expect(result.current.ttsSpeaking).toBe(false));
    expect(synthesis.speak).toHaveBeenCalled();
    act(() => result.current.speak('again', undefined, 'answer-1'));
    act(() => result.current.appendResponseToken('A sentence. ', true));
    act(() => result.current.finishResponseSpeech('fallback', vi.fn()));
    act(() => result.current.speakWithFallback('fallback text', vi.fn()));
    await waitFor(() => expect(voice.takeSpeechChunk).toHaveBeenCalled());
    act(() => result.current.stopSpeak());
    expect(synthesis.cancel).toHaveBeenCalled();
  });

  it('clears the speaking state when the browser never fires onend (iOS Safari)', async () => {
    vi.useFakeTimers();
    try {
      const synthesis = {
        speaking: false,
        pending: false,
        paused: false,
        getVoices: vi.fn(() => [{ lang: 'en-US' }]),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        resume: vi.fn(),
        cancel: vi.fn(),
        // Plays, then goes idle without ever invoking utterance.onend.
        speak: vi.fn(() => { synthesis.speaking = true; }),
      };
      Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: synthesis });
      Object.defineProperty(window, 'SpeechSynthesisUtterance', { configurable: true, value: FakeUtterance });
      voice.detectSpeechSynthesis.mockReturnValue(true);
      const onDone = vi.fn();
      const { result } = renderHook(() => useChatVoice(options()));
      act(() => result.current.speak('A short answer.', onDone, 'answer-ios'));
      expect(result.current.ttsSpeaking).toBe(true);

      // Still playing: the watchdog must not cut the speech.
      await act(async () => { vi.advanceTimersByTime(3000); });
      expect(result.current.ttsSpeaking).toBe(true);

      synthesis.speaking = false;
      await act(async () => { vi.advanceTimersByTime(2400); });
      expect(result.current.ttsSpeaking).toBe(false);
      expect(result.current.ttsActiveKey).toBeNull();
      expect(onDone).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
    }
  });

  it('uses backend TTS when the browser exposes no voices', async () => {
    const synthesis = {
      speaking: false,
      pending: false,
      getVoices: vi.fn(() => []),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      resume: vi.fn(),
      cancel: vi.fn(),
      speak: vi.fn(),
    };
    Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: synthesis });
    voice.detectSpeechSynthesis.mockReturnValue(true);
    const { result } = renderHook(() => useChatVoice(options()));

    act(() => result.current.speak('backend voice'));

    await waitFor(() => expect(voice.speakBackend).toHaveBeenCalled());
    expect(synthesis.speak).not.toHaveBeenCalled();
  });

  it('uses backend TTS when the browser has no speech synthesis API', async () => {
    const { result } = renderHook(() => useChatVoice(options()));

    act(() => result.current.speak('backend voice'));

    await waitFor(() => expect(voice.speakBackend).toHaveBeenCalled());
  });

  it('uses backend recording when browser recognition is unavailable', async () => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    voice.detectBackendVoice.mockReturnValue(true);
    const callbacks: any[] = [];
    recorder.startAudioRecorder.mockImplementation(async (value: any) => {
      callbacks.push(value);
      value.onStart?.();
      return { cancel: vi.fn(), stop: vi.fn() };
    });
    voice.transcribeAudio.mockResolvedValue('backend words');
    const opts = options();
    const { result } = renderHook(() => useChatVoice(opts));
    act(() => result.current.startDictation());
    await waitFor(() => expect(callbacks).toHaveLength(1));
    await act(async () => { await callbacks[0].onSilence(new Blob(['audio'], { type: 'audio/webm' })); });
    expect(opts.setInput).toHaveBeenCalledWith(expect.any(Function));
    callbacks[0].onError(new DOMException('denied', 'NotAllowedError'));
    expect(opts.toast.toast).toHaveBeenCalledWith('voiceMicPermissionDenied', 'error');
    act(() => result.current.stopVoice());
    expect(recorder.startAudioRecorder).toHaveBeenCalled();
  });

  it.each(['network', 'service-not-allowed', 'language-not-supported'])('falls back to backend recording when native call recognition reports %s', async (error) => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    Object.defineProperty(window, 'SpeechRecognition', { configurable: true, value: FakeRecognition });
    voice.detectSpeechRecognition.mockReturnValue(true);
    voice.detectBackendVoice.mockReturnValue(true);
    const callbacks: any[] = [];
    recorder.startAudioRecorder.mockImplementation(async (value: any) => {
      callbacks.push(value);
      value.onStart?.();
      return { cancel: vi.fn(), stop: vi.fn() };
    });
    const opts = options();
    const { result } = renderHook(() => useChatVoice(opts));

    act(() => result.current.startCall());
    FakeRecognition.instances[0].onerror?.({ error });

    await waitFor(() => expect(callbacks).toHaveLength(1));
    expect(result.current.callMode).toBe(true);
    expect(result.current.listening).toBe(true);
  });

  function backendRecorder() {
    const callbacks: any[] = [];
    recorder.startAudioRecorder.mockImplementation(async (value: any) => {
      callbacks.push(value);
      value.onStart?.();
      return { cancel: vi.fn(), stop: vi.fn() };
    });
    return callbacks;
  }

  it('falls back to browser recognition in call mode when local transcription is not installed (501)', async () => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    Object.defineProperty(window, 'SpeechRecognition', { configurable: true, value: FakeRecognition });
    voice.detectSpeechRecognition.mockReturnValue(true);
    voice.detectBackendVoice.mockReturnValue(true);
    const callbacks = backendRecorder();
    voice.transcribeAudio.mockRejectedValue(new VoiceSttUnavailableError(501));
    const opts = options();
    const { result } = renderHook(() => useChatVoice(opts));

    act(() => result.current.startCall());
    FakeRecognition.instances[0].onerror?.({ error: 'network' });
    await waitFor(() => expect(callbacks).toHaveLength(1));
    await act(async () => { await callbacks[0].onSilence(new Blob(['audio'], { type: 'audio/mp4' })); });

    expect(FakeRecognition.instances).toHaveLength(2);
    expect(FakeRecognition.instances[1].start).toHaveBeenCalled();
    expect(result.current.callMode).toBe(true);
    expect(opts.toast.toast).toHaveBeenCalledWith(expect.stringContaining('trinaxai update'), 'warning');

    // The browser recognizer is now the only path: its next network error ends the call instead of bouncing back.
    act(() => FakeRecognition.instances[1].onerror?.({ error: 'network' }));
    expect(callbacks).toHaveLength(1);
    expect(result.current.callMode).toBe(false);
  });

  it('stops with the fix command when local transcription is missing and the browser cannot recognize speech', async () => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    voice.detectBackendVoice.mockReturnValue(true);
    const callbacks = backendRecorder();
    voice.transcribeAudio.mockRejectedValue(new VoiceSttUnavailableError(501));
    const opts = options();
    const { result } = renderHook(() => useChatVoice(opts));

    act(() => result.current.startCall());
    await waitFor(() => expect(callbacks).toHaveLength(1));
    vi.useFakeTimers();
    try {
      await act(async () => { await callbacks[0].onSilence(new Blob(['audio'], { type: 'audio/webm' })); });
      await act(async () => { await vi.advanceTimersByTimeAsync(5_000); });
    } finally {
      vi.useRealTimers();
    }

    expect(result.current.callMode).toBe(false);
    expect(callbacks).toHaveLength(1);
    expect(opts.toast.toast).toHaveBeenCalledWith(expect.stringContaining('trinaxai update'), 'error');
  });

  it('keeps the call and listens again while the speech model is still downloading (503)', async () => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    voice.detectBackendVoice.mockReturnValue(true);
    const callbacks = backendRecorder();
    voice.transcribeAudio.mockRejectedValue(new VoiceSttUnavailableError(503));
    const opts = options();
    const { result } = renderHook(() => useChatVoice(opts));

    act(() => result.current.startCall());
    await waitFor(() => expect(callbacks).toHaveLength(1));
    vi.useFakeTimers();
    try {
      // More 503 answers than the retry cap: a download in progress is not an error streak.
      for (let turn = 0; turn < 4; turn += 1) {
        await act(async () => { await callbacks[turn].onSilence(new Blob(['audio'], { type: 'audio/webm' })); });
        await act(async () => { await vi.advanceTimersByTimeAsync(3_000); });
      }
    } finally {
      vi.useRealTimers();
    }

    expect(result.current.callMode).toBe(true);
    expect(callbacks).toHaveLength(5);
    expect(opts.toast.toast).toHaveBeenCalledWith(expect.stringMatching(/downloading/i), 'warning');
  });

  it('unlocks speech, reply playback and the microphone audio context from the call gesture', () => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    voice.detectBackendVoice.mockReturnValue(true);
    backendRecorder();
    const speak = vi.fn();
    Object.defineProperty(window, 'speechSynthesis', {
      configurable: true,
      value: { speak, cancel: vi.fn(), resume: vi.fn(), getVoices: () => [], addEventListener: vi.fn(), removeEventListener: vi.fn() },
    });
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance);
    const opts = options();
    const { result } = renderHook(() => useChatVoice(opts));

    try {
      act(() => result.current.startCall());

      expect(recorder.unlockAudioCapture).toHaveBeenCalledOnce();
      expect(voice.unlockBackendAudio).toHaveBeenCalledOnce();
      expect(speak).toHaveBeenCalledOnce();
      act(() => result.current.stopVoice());
      expect(recorder.releaseAudioCapture).toHaveBeenCalled();
      expect(voice.releaseBackendAudio).toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('ends the call with a clear message when there is no microphone', async () => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
    voice.detectBackendVoice.mockReturnValue(true);
    recorder.startAudioRecorder.mockRejectedValue(new DOMException('none', 'NotFoundError'));
    const opts = options();
    const { result } = renderHook(() => useChatVoice(opts));

    await act(async () => { result.current.startCall(); });

    await waitFor(() => expect(result.current.callMode).toBe(false));
    expect(opts.toast.toast).toHaveBeenCalledWith('voiceNoMicrophone', 'error');
  });
});
