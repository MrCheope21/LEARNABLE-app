import { useEffect, useState, type ComponentType } from "react";

type FormulaProps = { tex: string; block: boolean };

const FORMULA = /\s?\$\$([\s\S]+?)\$\$\s?|\\\(([\s\S]+?)\\\)/g;

let loaded: ComponentType<FormulaProps> | null = null;

/** The formula, or its source until KaTeX arrives (and if it can't, without a network). */
function LazyFormula(props: FormulaProps) {
  const [Formula, setFormula] = useState<ComponentType<FormulaProps> | null>(() => loaded);
  useEffect(() => {
    if (Formula) return;
    let current = true;
    import("./Formula").then(
      (module) => {
        loaded = module.default;
        if (current) setFormula(() => module.default);
      },
      () => undefined,
    );
    return () => {
      current = false;
    };
  }, [Formula]);
  return Formula ? <Formula {...props} /> : <span className={props.block ? "formula-block" : undefined}>{props.tex}</span>;
}

/**
 * Text that may hold LaTeX formulas: `$$…$$` on a line of its own, `\(…\)` within a sentence.
 * A single `$` is always money.
 */
export function MathText({ text }: { text: string }) {
  const parts = [];
  let end = 0;
  for (const match of text.matchAll(FORMULA)) {
    if (match.index > end) parts.push(text.slice(end, match.index));
    parts.push(<LazyFormula key={match.index} tex={(match[1] ?? match[2] ?? "").trim()} block={match[1] !== undefined} />);
    end = match.index + match[0].length;
  }
  return (
    <>
      {parts}
      {text.slice(end)}
    </>
  );
}
