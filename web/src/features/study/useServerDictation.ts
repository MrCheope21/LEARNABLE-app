import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { dictation } from "../../api/endpoints";
import { useI18n } from "../../i18n";
import type { MessageKey } from "../../i18n/messages/en";
import { toWav } from "./recording";

interface Options {
  /** Two-letter language of the course. */
  language: string;
  /** What the student already sees (concept and question): helps with the subject's terms. */
  context: string;
  maxSeconds: number;
  onFinal: (text: string) => void;
  /** The server couldn't transcribe: the caller can go back to the browser's recognition. */
  onUnavailable: () => void;
}

/**
 * Dictation transcribed by the server: the whole recording is sent when the student stops, and
 * its text then goes to `onFinal`. `cancel` throws the recording away.
 */
export function useServerDictation(options: Options) {
  const { t } = useI18n();
  const [phase, setPhase] = useState<"idle" | "listening" | "transcribing">("idle");
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(options);
  useEffect(() => {
    latest.current = options;
  });
  const recorder = useRef<MediaRecorder | null>(null);
  // Each recording has a number; cancelling moves on, so whatever arrives late is ignored.
  const run = useRef(0);
  const busy = useRef(false);

  const stop = useCallback(() => {
    if (recorder.current?.state === "recording") recorder.current.stop();
  }, []);

  const cancel = useCallback(() => {
    run.current += 1;
    busy.current = false;
    stop();
    recorder.current = null;
    setPhase("idle");
  }, [stop]);

  const start = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    const id = ++run.current;
    const current = () => run.current === id;
    const finish = (message: MessageKey | null) => {
      busy.current = false;
      recorder.current = null;
      setPhase("idle");
      setError(message && t(message));
    };
    setError(null);

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, noiseSuppression: true } });
    } catch (e) {
      if (current()) finish(e instanceof DOMException && e.name === "NotFoundError" ? "dictation.noMic" : "dictation.blocked");
      return;
    }
    const release = () => stream.getTracks().forEach((track) => track.stop());
    if (!current()) return release();

    const transcribe = async (chunks: Blob[], type: string) => {
      setPhase("transcribing");
      try {
        const { language, context } = latest.current;
        const { text } = await dictation.transcribe(await toWav(new Blob(chunks, { type })), language, context);
        if (!current()) return;
        if (text) latest.current.onFinal(text);
        finish(text ? null : "dictation.silent");
      } catch (e) {
        if (!current()) return;
        finish(e instanceof ApiError && e.errorType === "quota_exceeded" ? "dictation.limit" : "dictation.failed");
        latest.current.onUnavailable();
      }
    };

    try {
      const next = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      let timer = 0;
      next.ondataavailable = (event) => {
        if (event.data.size) chunks.push(event.data);
      };
      next.onstop = () => {
        window.clearTimeout(timer);
        release();
        if (current()) void transcribe(chunks, next.mimeType);
      };
      recorder.current = next;
      next.start();
      timer = window.setTimeout(() => {
        if (next.state === "recording") next.stop();
      }, latest.current.maxSeconds * 1000);
      setPhase("listening");
    } catch {
      release();
      finish("dictation.failed");
      latest.current.onUnavailable();
    }
  }, [t]);

  useEffect(() => cancel, [cancel]);

  return { listening: phase === "listening", transcribing: phase === "transcribing", error, start, stop, cancel };
}
