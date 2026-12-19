import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useI18n } from "../i18n";

function read(key: string): Set<string> {
  try {
    const raw = localStorage.getItem(key);
    return new Set(raw ? (JSON.parse(raw) as string[]) : []);
  } catch {
    return new Set();
  }
}

function write(key: string, ids: Set<string>) {
  try {
    localStorage.setItem(key, JSON.stringify([...ids]));
  } catch {
    // Private mode or blocked storage: collapsing still works, it just isn't remembered.
  }
}

/**
 * Which sections are collapsed, remembered per browser under `storageKey` (e.g. one key per
 * course). Everything starts expanded. The functions stay the same while the set does (`toggle`
 * and `setAll` always), so a long list can skip the rows that didn't change.
 */
export function useCollapsed(storageKey: string) {
  const [state, setState] = useState(() => ({ key: storageKey, ids: read(storageKey), changed: false }));
  // Switching to another course reads that course's set.
  if (state.key !== storageKey) setState({ key: storageKey, ids: read(storageKey), changed: false });
  useEffect(() => {
    if (state.changed) write(state.key, state.ids);
  }, [state]);
  const { ids } = state;
  const isCollapsed = useCallback((id: string) => ids.has(id), [ids]);
  const setAll = useCallback((sectionIds: string[], collapsed: boolean) => setState((s) => ({ ...s, ids: withAll(s.ids, sectionIds, collapsed), changed: true })), []);
  const toggle = useCallback((id: string) => setState((s) => ({ ...s, ids: withAll(s.ids, [id], !s.ids.has(id)), changed: true })), []);
  return { isCollapsed, toggle, setAll };
}

function withAll(ids: Set<string>, sectionIds: string[], collapsed: boolean): Set<string> {
  const next = new Set(ids);
  for (const id of sectionIds) {
    if (collapsed) next.add(id);
    else next.delete(id);
  }
  return next;
}

/** The chevron that collapses or expands the section with id `controls`. */
export function CollapseToggle({
  expanded,
  onToggle,
  label,
  controls,
}: {
  expanded: boolean;
  onToggle: () => void;
  label: string;
  controls: string;
}) {
  const { t } = useI18n();
  return (
    <button
      type="button"
      className={expanded ? "collapse-toggle expanded" : "collapse-toggle"}
      aria-expanded={expanded}
      aria-controls={controls}
      aria-label={t(expanded ? "common.collapse" : "common.expand", { label })}
      onClick={onToggle}
    >
      <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" focusable="false">
        <path d="M6 3.5 10.5 8 6 12.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </button>
  );
}

/**
 * A heading with a collapse chevron, over a body that hides when collapsed. The body stays
 * mounted (only `hidden`), so an open editor or a drag list keeps its state.
 */
export function CollapsibleSection({
  id,
  label,
  expanded,
  onToggle,
  heading,
  collapsedSummary,
  className,
  as: Tag = "div",
  labelledBy,
  children,
}: {
  id: string;
  label: string;
  expanded: boolean;
  onToggle: () => void;
  heading: ReactNode;
  /** Shown next to the heading while collapsed, e.g. "3 questions". */
  collapsedSummary?: ReactNode;
  className?: string;
  as?: "div" | "section";
  labelledBy?: string;
  children: ReactNode;
}) {
  const bodyId = `section-body-${id}`;
  return (
    <Tag className={className} aria-labelledby={labelledBy}>
      <div className="section-heading">
        <CollapseToggle expanded={expanded} onToggle={onToggle} label={label} controls={bodyId} />
        {heading}
        {!expanded && collapsedSummary}
      </div>
      <div id={bodyId} hidden={!expanded}>
        {children}
      </div>
    </Tag>
  );
}
