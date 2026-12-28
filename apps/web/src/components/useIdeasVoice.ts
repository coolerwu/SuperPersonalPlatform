import { useCallback, useEffect, useRef, useState } from "react";

import { api, errorText } from "../api";
import {
  VOICE_MAX_SECONDS,
  VOICE_MESSAGES,
  VOICE_MIME_CANDIDATES,
} from "../voiceInput";

export type VoicePhase = "idle" | "starting" | "recording" | "transcribing";

/**
 * Speech-to-text for the ideas composer. Follows the chat voice input: record
 * with MediaRecorder, transcribe through /api/asr/transcribe, hand the text to
 * the caller to append. The audio itself is never kept.
 */
export function useIdeasVoice({
  enabled,
  onTranscribed,
}: {
  enabled: boolean;
  onTranscribed: (text: string) => void;
}) {
  const [status, setStatus] = useState<VoicePhase>("idle");
  const [seconds, setSeconds] = useState(0);
  const [notice, setNotice] = useState("");

  const statusRef = useRef<VoicePhase>("idle");
  statusRef.current = status;
  const onTranscribedRef = useRef(onTranscribed);
  onTranscribedRef.current = onTranscribed;
  const mountedRef = useRef(true);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);
  const startedAtRef = useRef(0);
  const limitRef = useRef(false);

  const setPhase = useCallback((phase: VoicePhase) => {
    statusRef.current = phase;
    setStatus(phase);
  }, []);

  const releaseStream = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    recorderRef.current = null;
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      const recorder = recorderRef.current;
      if (recorder) {
        recorder.ondataavailable = null;
        recorder.onstop = null;
        if (recorder.state !== "inactive") recorder.stop();
      }
      releaseStream();
    };
  }, [releaseStream]);

  useEffect(() => {
    if (!notice || status !== "idle") return;
    const timer = window.setTimeout(() => setNotice(""), 3200);
    return () => window.clearTimeout(timer);
  }, [notice, status]);

  const finish = useCallback(
    async (mimeType: string) => {
      const chunks = chunksRef.current;
      chunksRef.current = [];
      releaseStream();
      const elapsed = (Date.now() - startedAtRef.current) / 1000;
      if (elapsed < 0.5) {
        setPhase("idle");
        setNotice(VOICE_MESSAGES.tooShort);
        return;
      }
      const type = mimeType || "audio/webm";
      const extension = type.includes("mp4")
        ? "mp4"
        : type.includes("ogg")
          ? "ogg"
          : "webm";
      const file = new File(chunks, `recording.${extension}`, { type });
      setPhase("transcribing");
      setNotice(
        limitRef.current
          ? VOICE_MESSAGES.limitTranscribing
          : VOICE_MESSAGES.transcribing,
      );
      try {
        const result = await api.transcribeAudio(file);
        if (!mountedRef.current) return;
        const text = result.text.trim();
        if (!text) {
          setNotice(VOICE_MESSAGES.emptyResult);
          return;
        }
        onTranscribedRef.current(text);
        setNotice(limitRef.current ? VOICE_MESSAGES.limitAppended : "");
      } catch (exc) {
        if (mountedRef.current) setNotice(errorText(exc));
      } finally {
        limitRef.current = false;
        if (mountedRef.current) setPhase("idle");
      }
    },
    [releaseStream, setPhase],
  );

  const stop = useCallback((kind: "stop" | "limit" = "stop") => {
    const recorder = recorderRef.current;
    if (!recorder || recorder.state === "inactive") return;
    if (kind === "limit") {
      limitRef.current = true;
      setNotice(VOICE_MESSAGES.limitTranscribing);
    }
    recorder.stop();
  }, []);

  const start = useCallback(async () => {
    if (!enabled || statusRef.current !== "idle") return;
    if (
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setNotice(VOICE_MESSAGES.unsupported);
      return;
    }
    setNotice("");
    limitRef.current = false;
    setPhase("starting");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
      if (!mountedRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      const mimeType =
        VOICE_MIME_CANDIDATES.find((item) =>
          MediaRecorder.isTypeSupported?.(item),
        ) ?? "";
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);
      chunksRef.current = [];
      streamRef.current = stream;
      recorderRef.current = recorder;
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onstop = () => {
        void finish(recorder.mimeType || mimeType);
      };
      startedAtRef.current = Date.now();
      setSeconds(0);
      setPhase("recording");
      recorder.start(1000);
      timerRef.current = window.setInterval(() => {
        const elapsed = Math.floor((Date.now() - startedAtRef.current) / 1000);
        setSeconds(elapsed);
        if (elapsed >= VOICE_MAX_SECONDS) stop("limit");
      }, 500);
    } catch {
      releaseStream();
      setPhase("idle");
      setNotice(VOICE_MESSAGES.microphoneDenied);
    }
  }, [enabled, finish, releaseStream, setPhase, stop]);

  const toggle = useCallback(() => {
    if (statusRef.current === "recording") stop("stop");
    else if (statusRef.current === "idle") void start();
  }, [start, stop]);

  return { status, seconds, notice, toggle };
}
