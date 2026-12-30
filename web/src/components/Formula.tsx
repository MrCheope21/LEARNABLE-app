import { renderToString } from "katex";
import "katex/dist/katex.min.css";

/** A typeset LaTeX formula. In a file of its own: KaTeX is only downloaded where there is one. */
export default function Formula({ tex, block }: { tex: string; block: boolean }) {
  // KaTeX escapes the text it is given, and `trust` stays off: no links, images or HTML.
  // KaTeX's own display mode never wraps: in-line mode with \displaystyle looks the same and, on a
  // phone, continues a long formula on the next line after "=" or "+".
  const html = renderToString(block ? `\\displaystyle ${tex}` : tex, { throwOnError: false });
  return <span className={block ? "formula formula-block" : "formula"} dangerouslySetInnerHTML={{ __html: html }} />;
}
