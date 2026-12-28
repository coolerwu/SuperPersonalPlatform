/**
 * Shared pieces of the speech-to-text input used by both the chat composer
 * and the ideas composer. The recorders themselves stay next to their
 * composers because their flows differ (chat can also send), but the limits,
 * mime candidates and user-facing wording live here.
 */

export const VOICE_MIME_CANDIDATES = [
  "audio/webm;codecs=opus",
  "audio/ogg;codecs=opus",
  "audio/mp4",
];

export const VOICE_MAX_SECONDS = 120;

export const VOICE_MESSAGES = {
  tooShort: "录音太短，请重试",
  transcribing: "正在转写…",
  limitTranscribing: "已到 2 分钟上限，正在转写…",
  limitAppended: "已到 2 分钟上限，文字已放入输入框",
  emptyResult: "没有识别到语音内容",
  microphoneDenied: "无法访问麦克风，请检查浏览器权限",
  unsupported: "当前浏览器无法录音",
} as const;

export function voiceClock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
