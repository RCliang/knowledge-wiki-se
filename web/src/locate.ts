/**
 * Finding, in a source document, the passage a wiki sentence was written from.
 *
 * The sentence is the model's retelling, so the words rarely match exactly. What survives retelling are
 * the specifics: numbers, dates, identifiers and technical terms. Each of those is looked for on every
 * line of the document; a term that is all over the document counts for little, one that appears in a
 * single place counts for a lot. The passage is the run of lines that covers most of the sentence's
 * specifics. It is a best guess: the page says where it looked, and offers a plain search beside it.
 */

export interface Location {
  /** Number (1-based) of the line the sentence most likely came from; null when nothing matches well enough. */
  line: number | null;
  /** First and last line (1-based) of the passage to highlight; empty when `line` is null. */
  from: number;
  to: number;
  /** The most distinctive term of the sentence, to fall back to a plain search with. */
  keyword: string;
}

interface Term {
  text: string;
  weight: number; // how much a term of this kind says about where the sentence came from
  exact: boolean; // match whole (a number is not a digit inside another number, a word not part of a longer one)
}

const TERM =
  /\d{4}-\d{1,2}-\d{1,2}|\d+(?:[.,]\d+)*%?|[A-Za-z_][A-Za-z0-9_]*(?:[-./][A-Za-z0-9_]+)*|[\u4e00-\u9fff]+/g;
const WINDOW = 1; // a sentence may be spread over the lines next to its main one
const MIN_COVERAGE = 0.35; // share of the sentence's specifics the passage must cover
const MAX_LINES_FOR_ONE_TERM = 3; // a sentence that is a single term must point at few places to count

function terms(sentence: string): Term[] {
  const found: Term[] = [];
  for (const match of sentence.matchAll(TERM)) {
    const text = match[0];
    if (/^\d{4}-/.test(text)) found.push({ text, weight: 4, exact: true });
    else if (/^\d/.test(text)) found.push({ text, weight: 3, exact: true });
    else if (/^[A-Za-z_]/.test(text)) found.push({ text, weight: 2, exact: true });
    else if (text.length === 1) found.push({ text, weight: 0.5, exact: false });
    else for (let i = 0; i < text.length - 1; i += 1) found.push({ text: text.slice(i, i + 2), weight: 1, exact: false });
  }
  return found;
}

export function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function holds(term: Term, line: string): boolean {
  if (!term.exact) return line.includes(term.text);
  const text = escapeRegExp(term.text);
  // A number is not a digit inside another one ("3" is not in "3000", "3.5" or "v3"); a word is whole.
  const pattern = /^\d/.test(term.text)
    ? new RegExp(`(?<![a-z0-9_.])${text}(?![0-9]|\\.\\d)`)
    : new RegExp(`(?<![a-z0-9_])${text}(?![a-z0-9_])`);
  return pattern.test(line);
}

export function locateQuote(lines: string[], sentence: string): Location {
  const none = { line: null, from: 0, to: 0, keyword: '' };
  const withoutCitations = sentence.replace(/\[source:[^\]]*\]|\[\[[^\]]*\]/g, ' ');
  const found = terms(withoutCitations);
  if (!found.length || !lines.length) return none;
  const lowered = lines.map((line) => line.toLowerCase());

  const onLine: number[][] = [];
  const weight: number[] = [];
  found.forEach((term, t) => {
    onLine[t] = [];
    lowered.forEach((line, i) => {
      if (holds(term, line)) onLine[t].push(i);
    });
    weight[t] = term.weight * (Math.log((lines.length + 1) / (onLine[t].length + 1)) + 1);
  });
  const every = found.map((_, t) => t);
  const occurring = every.filter((t) => onLine[t].length > 0);
  const strongest = (candidates: number[]) => candidates.reduce((best, t) => (weight[t] > weight[best] ? t : best));
  // A term that is in the document makes a search that finds something; one that is not finds nothing, which is the truth.
  const keyword = found[strongest(occurring.length ? occurring : every)].text;
  if (!occurring.length) return { ...none, keyword };

  const perLine = lines.map(() => 0);
  occurring.forEach((t) => onLine[t].forEach((i) => { perLine[i] += weight[t]; }));
  const anchor = perLine.reduce((best, score, i) => (score > perLine[best] ? i : best), 0);
  const near = (i: number) => Math.abs(i - anchor) <= WINDOW;
  const total = every.reduce((sum, t) => sum + weight[t], 0);
  // Measured against the whole sentence, each term counted once: one that is mostly about something
  // the document does not say belongs to another document, however much it shares a term with lines here.
  const termsHere = occurring.filter((t) => onLine[t].some(near));
  const score = termsHere.reduce((sum, t) => sum + weight[t], 0);
  // One term alone points nowhere unless it is in few places; two or more must sit together.
  const oneRareTerm = occurring.length === 1 && onLine[occurring[0]].length <= MAX_LINES_FOR_ONE_TERM;
  if (score < MIN_COVERAGE * total || (termsHere.length < 2 && !oneRareTerm)) return { ...none, keyword };

  // Highlight the neighbours only when they carry part of the sentence too.
  const worth = (i: number) => (perLine[i] ?? 0) >= 0.15 * perLine[anchor];
  return {
    line: anchor + 1,
    from: (worth(anchor - 1) ? anchor - 1 : anchor) + 1,
    to: (worth(anchor + 1) ? anchor + 1 : anchor) + 1,
    keyword,
  };
}

/** Lines (1-based numbers) containing the text, case-insensitively. */
export function findLines(text: string, query: string): number[] {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  const found: number[] = [];
  text.split('\n').forEach((line, i) => {
    if (line.toLowerCase().includes(needle)) found.push(i + 1);
  });
  return found;
}

/** The first line of a wiki page or answer that cites a document (by slug). */
export function citationQuote(text: string, slug: string): string | undefined {
  const citation = new RegExp(`\\[source:\\s*${escapeRegExp(slug)}(?:-part\\d+)?\\s*(?=[|\\]])`);
  const line = text.split('\n').find((candidate) => citation.test(candidate));
  return line?.replace(/^\s*(?:[-*>]|\d+\.)\s*/, '').trim() || undefined;
}

/** Scrolls the code block so that a line sits in the middle of view. Returns false while the line is not rendered yet. */
export function revealLine(pre: HTMLElement | null, lineNumber: number): boolean {
  const line = pre?.querySelector<HTMLElement>(`[data-line="${lineNumber}"]`);
  if (!pre || !line) return false;
  for (let node: HTMLElement | null = line; node && node !== document.body; node = node.parentElement) {
    const { overflowY } = getComputedStyle(node);
    if (overflowY !== 'auto' && overflowY !== 'scroll') continue;
    const top = line.getBoundingClientRect().top - node.getBoundingClientRect().top + node.scrollTop;
    node.scrollTo({ top: top - node.clientHeight / 2 + line.clientHeight / 2, behavior: 'smooth' });
    return true;
  }
  return true; // nothing scrolls: the whole document is in view
}

/** Reveals a line as soon as the code block has rendered it (it draws its lines a moment after the
 * text arrives). Returns a function that stops waiting. */
export function revealWhenRendered(pre: () => HTMLElement | null, lineNumber: number): () => void {
  let waiting = true;
  const started = performance.now();
  const attempt = () => {
    if (!waiting) return;
    if (revealLine(pre(), lineNumber) || performance.now() - started > 2000) return;
    window.setTimeout(attempt, 50);
  };
  attempt();
  return () => {
    waiting = false;
  };
}
