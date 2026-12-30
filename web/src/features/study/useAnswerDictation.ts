import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { dictation as dictationApi } from "../../api/endpoints";
import { canRecord } from "./recording";
import { useDictation } from "./useDictation";
import { useServerDictation } from "./useServerDictation";

const statusKey = ["dictation"];

/**
 * Dictation for one question: transcribed by the server when it offers that, else by the
 * browser's own recognition, which also takes over if the server can't go on.
 */
export function useAnswerDictation(language: string, questionId: string, context: string, onFinal: (text: string) => void) {
  const client = useQueryClient();
  const status = useQuery({ queryKey: statusKey, queryFn: dictationApi.status, staleTime: 60_000, retry: false });
  const [serverFailed, setServerFailed] = useState(false);
  const browser = useDictation(language, onFinal);
  const server = useServerDictation({
    language: language.slice(0, 2).toLowerCase(),
    context,
    maxSeconds: status.data?.max_seconds ?? 0,
    onFinal: (text) => {
      onFinal(text);
      void client.invalidateQueries({ queryKey: statusKey });
    },
    onUnavailable: () => {
      // With no recognition in the browser, trying the server again is the only way to dictate.
      if (browser.supported) setServerFailed(true);
      void client.invalidateQueries({ queryKey: statusKey });
    },
  });
  // What is said belongs to the question it was said for.
  const cancelServer = server.cancel;
  const cancelBrowser = browser.cancel;
  useEffect(
    () => () => {
      cancelServer();
      cancelBrowser();
    },
    [questionId, cancelServer, cancelBrowser],
  );

  const recording = server.listening || server.transcribing;
  const onServer = recording || (status.data?.available === true && canRecord() && !serverFailed);
  return {
    supported: onServer || browser.supported,
    onServer,
    listening: onServer ? server.listening : browser.listening,
    transcribing: server.transcribing,
    interim: browser.interim,
    error: browser.error ?? (browser.listening ? null : server.error),
    start: onServer ? server.start : browser.start,
    stop: onServer ? server.stop : browser.stop,
    /** The text of this recording hasn't arrived yet: submitting now would lose it. */
    waiting: recording,
  };
}
