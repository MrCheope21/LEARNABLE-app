import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { failWith, mockApi, ok, sequence } from "../../test/mockApi";
import { fixtures } from "../../test/fixtures";
import { renderApp } from "../../test/render";
import { encodeWav } from "./recording";

const course = fixtures.session.course_id;
const released = vi.fn();

class FakeRecorder {
  state = "inactive";
  mimeType = "audio/webm";
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["sound"]) });
    this.onstop?.();
  }
}

class FakeAudioContext {
  decodeAudioData() {
    return Promise.resolve({ numberOfChannels: 1, length: 4, getChannelData: () => new Float32Array([0, 0.5, -0.5, 1]) });
  }
}

const getUserMedia = vi.fn();

// jsdom's Blob has no arrayBuffer(); browsers do.
function bytesOf(this: Blob): Promise<ArrayBuffer> {
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as ArrayBuffer);
    reader.readAsArrayBuffer(this);
  });
}
Blob.prototype.arrayBuffer ??= bytesOf;

beforeEach(() => {
  released.mockClear();
  getUserMedia.mockReset().mockResolvedValue({ getTracks: () => [{ stop: released }] });
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  vi.stubGlobal("OfflineAudioContext", FakeAudioContext);
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia } });
});

afterEach(() => {
  Reflect.deleteProperty(navigator, "mediaDevices");
  Reflect.deleteProperty(window, "webkitSpeechRecognition");
});

type Route = Parameters<typeof mockApi>[0][number][2];

function backend(transcribe: Route, status: Route = ok({ available: true, max_seconds: 120 })) {
  return mockApi([
    ["GET", /\/dictation$/, status],
    ["POST", /\/dictation$/, transcribe],
    ["POST", /\/review-sessions$/, ok(fixtures.session)],
    ["GET", /\/review-sessions\/[^/]+\/next$/, sequence(fixtures.card_learn, fixtures.card_done)],
    ["POST", /\/review-sessions\/[^/]+\/answers$/, ok(fixtures.answer_result)],
    ["GET", /\/courses\/[^/]+$/, ok({ id: course, title: "Diritto", language: "it" })],
  ]);
}

async function toQuestion() {
  const user = userEvent.setup();
  renderApp(`/study/${course}?intent=LEARN`);
  await user.click(await screen.findByRole("button", { name: /I'm ready/ }));
  return user;
}

describe("voice answers transcribed by the server", () => {
  it("records, transcribes when stopped, and adds the text to the answer", async () => {
    const { requests } = backend(ok({ text: "la banca acquista" }));
    const user = await toQuestion();
    await user.type(screen.getByLabelText("Your answer"), "Nel mutuo");

    await user.click(await screen.findByRole("button", { name: "Speak your answer" }));
    const stop = await screen.findByRole("button", { name: "Stop listening" });
    // The words being spoken aren't in the answer yet: it can't be sent without them.
    expect(screen.getByRole("button", { name: /Submit/ })).toBeDisabled();
    await user.click(stop);

    await waitFor(() => expect(screen.getByLabelText("Your answer")).toHaveValue("Nel mutuo la banca acquista"));
    expect(released).toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /Submit/ }));
    await screen.findByText("Good");
    expect(requests.find((r) => r.path.endsWith("/answers"))?.body).toMatchObject({
      text: "Nel mutuo la banca acquista",
      method: "VOICE",
    });
  });

  it("goes back to the browser's recognition when the server can't go on", async () => {
    const started = vi.fn();
    vi.stubGlobal("webkitSpeechRecognition", class {
      start = started;
      stop() {}
      abort() {}
    });
    backend(failWith(429, "quota_exceeded"));
    const user = await toQuestion();
    await user.click(await screen.findByRole("button", { name: "Speak your answer" }));
    await waitFor(() => expect(getUserMedia).toHaveBeenCalled());
    await user.click(await screen.findByRole("button", { name: "Stop listening" }));
    expect(await screen.findByText(/dictation minutes are used up/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Speak your answer" }));
    expect(started).toHaveBeenCalled();
  });

  it("explains a blocked microphone and sends nothing", async () => {
    getUserMedia.mockRejectedValue(new DOMException("no", "NotAllowedError"));
    const { requests } = backend(ok({ text: "x" }));
    const user = await toQuestion();
    await user.click(await screen.findByRole("button", { name: "Speak your answer" }));
    expect(await screen.findByText(/microphone is blocked/)).toBeInTheDocument();
    expect(requests.some((r) => r.method === "POST" && r.path.endsWith("/dictation"))).toBe(false);
  });

  it("throws the recording away when leaving the question", async () => {
    const { requests } = backend(ok({ text: "x" }));
    const user = userEvent.setup();
    const view = renderApp(`/study/${course}?intent=LEARN`);
    await user.click(await screen.findByRole("button", { name: /I'm ready/ }));
    await user.click(await screen.findByRole("button", { name: "Speak your answer" }));
    await screen.findByRole("button", { name: "Stop listening" });
    act(() => view.unmount());
    expect(released).toHaveBeenCalled();
    expect(requests.some((r) => r.method === "POST" && r.path.endsWith("/dictation"))).toBe(false);
  });
});

it("writes 16 kHz mono 16-bit WAV", async () => {
  const wav = encodeWav(new Float32Array([0, 1, -1]));
  const view = new DataView(await wav.arrayBuffer());
  expect(wav.size).toBe(44 + 6);
  expect([view.getUint16(22, true), view.getUint32(24, true), view.getUint16(34, true)]).toEqual([1, 16000, 16]);
  expect([view.getInt16(44, true), view.getInt16(46, true), view.getInt16(48, true)]).toEqual([0, 32767, -32768]);
});
