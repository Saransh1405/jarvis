import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, PlanLimitError, UnauthorizedError, writeDown } from "./api";

export const LONGEST = 180; // seconds
const MOST_BYTES = 720_000; // the gateway takes 1 MiB, and sending it as text makes it a third larger
const SHORTEST = 0.5;
const KINDS = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];

export const canDictate = () => typeof MediaRecorder !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia);

const whyNot = (e: unknown) => {
  const name = e instanceof DOMException ? e.name : "";
  return name === "NotAllowedError" ? "Your browser isn’t letting Jarvis use the microphone. Allow it for this site in the browser’s settings, then try again."
    : name === "NotFoundError" ? "I couldn’t find a microphone. Connect one and try again."
    : "The microphone didn’t start. Another app may be using it.";
};

/** Speaking instead of typing. onWords gets what was said, to check before it is sent. */
export function useDictation(onWords: (words: string) => void) {
  const [state, setState] = useState<"off" | "asking" | "listening" | "writing">("off");
  const [seconds, setSeconds] = useState(0);
  const [problem, setProblem] = useState("");
  const [unwritten, setUnwritten] = useState<Blob | null>(null); // kept so that a bad connection doesn't lose it
  const turn = useRef(0); // a later turn makes earlier ones stop mattering
  const finish = useRef(() => {});
  const release = useRef(() => {});
  const give = useRef(onWords);
  give.current = onWords;

  const end = useCallback(() => { turn.current++; release.current(); }, []);
  useEffect(() => end, [end]);

  const write = async (sound: Blob) => {
    const mine = ++turn.current;
    setProblem("");
    setUnwritten(null);
    setState("writing");
    try {
      const words = await writeDown(sound);
      if (mine !== turn.current) return;
      if (words) give.current(words);
      else setProblem("I couldn’t hear anything in that. Check your microphone and try again.");
    } catch (e) {
      if (mine !== turn.current) return;
      setProblem(e instanceof Error ? e.message : "I couldn’t write that down. Try again.");
      const again = !(e instanceof PlanLimitError || e instanceof UnauthorizedError || (e instanceof ApiError && e.status < 500 && e.status !== 429));
      if (again) setUnwritten(sound);
    }
    setState("off");
  };

  const start = async () => {
    const mine = ++turn.current;
    setProblem("");
    setUnwritten(null);
    setSeconds(0);
    setState("asking");
    let mic: MediaStream | undefined;
    try {
      mic = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
      if (mine !== turn.current) return mic.getTracks().forEach((t) => t.stop());
      const recorder = new MediaRecorder(mic, { mimeType: KINDS.find((k) => MediaRecorder.isTypeSupported(k)), audioBitsPerSecond: 24_000 });
      const pieces: Blob[] = [];
      let size = 0;
      const began = performance.now();
      const length = () => (performance.now() - began) / 1000;
      const stop = () => { if (recorder.state !== "inactive") recorder.stop(); };
      const clock = setInterval(() => { setSeconds(Math.min(Math.floor(length()), LONGEST)); if (length() >= LONGEST) stop(); }, 250);
      const letGo = () => { clearInterval(clock); stop(); mic!.getTracks().forEach((t) => t.stop()); };
      recorder.ondataavailable = (e) => { pieces.push(e.data); size += e.data.size; if (size > MOST_BYTES) stop(); };
      recorder.onstop = () => { // also when the microphone is unplugged, or the phone takes it for a call
        const spoke = length();
        letGo();
        if (mine !== turn.current) return;
        if (spoke < SHORTEST || !size) { setState("off"); setProblem("That was too short. Tap the microphone, speak, then tap the tick."); }
        else void write(new Blob(pieces, { type: recorder.mimeType }));
      };
      finish.current = stop;
      release.current = letGo;
      recorder.start(1000);
      setState("listening");
    } catch (e) {
      mic?.getTracks().forEach((t) => t.stop());
      if (mine !== turn.current) return;
      setState("off");
      setProblem(whyNot(e));
    }
  };

  return {
    state, seconds, problem, start,
    finish: () => finish.current(),
    /** Forget what was said, or the problem. */
    cancel: () => { end(); setState("off"); setProblem(""); setUnwritten(null); },
    /** Only when trying again could work. */
    again: unwritten ? () => void write(unwritten) : null,
  };
}
