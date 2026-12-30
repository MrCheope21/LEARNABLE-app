import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useI18n } from "../i18n";
import type { MessageKey } from "../i18n/messages/en";

/**
 * A "?" button next to a heading: opens a short explanation of that part of the screen, with a
 * link to the matching guide section. Closes on Escape or a click elsewhere.
 */
export function HelpTip({ text, topic, guide }: { text: MessageKey; topic: string; guide?: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const id = useId();
  const box = useRef<HTMLSpanElement>(null);
  const bubble = useRef<HTMLSpanElement>(null);
  // Sideways shift that keeps the bubble inside the window (a "?" near the right edge would
  // otherwise open it off screen).
  const [shift, setShift] = useState(0);
  useLayoutEffect(() => {
    if (!open || !bubble.current) {
      setShift(0);
      return;
    }
    const margin = 12;
    const rect = bubble.current.getBoundingClientRect();
    const left = rect.left - shift;
    const right = rect.right - shift;
    const width = document.documentElement.clientWidth;
    if (right > width - margin) setShift(Math.max(margin - left, width - margin - right));
    else if (left < margin) setShift(margin - left);
    else setShift(0);
    // Measured once per opening; shift is what this effect sets.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !box.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  return (
    <span className="help-tip" ref={box}>
      <button
        type="button"
        className="help-button"
        aria-expanded={open}
        aria-controls={id}
        aria-label={t("help.button", { topic })}
        onClick={() => setOpen((v) => !v)}
      >
        ?
      </button>
      {open && (
        <span className="help-bubble" id={id} role="note" ref={bubble} style={shift ? { transform: `translateX(${shift}px)` } : undefined}>
          {t(text)}
          {guide && (
            <Link to={`/guide#guide-${guide}`} onClick={() => setOpen(false)}>
              {t("help.more")}
            </Link>
          )}
        </span>
      )}
    </span>
  );
}
