// Only deterministic public answer formats can introduce a subject.
// This is a typing aid. It grants no access to the underlying source.
export function subject(text: string): string | undefined {
  if (/(?:^|\. )PRJ-001 2026-Q3 (?:remaining USD|· USD)/.test(text))
    return "PRJ-001 in 2026-Q3";
  return /^(CTR-\d+|CR-\d+) (?:supplier|contract ceiling|notice|amendment increase|approved amount|approval date): /.exec(
    text,
  )?.[1];
}

export function expand(topic: string | undefined, input: string) {
  const q = input.trim().replace(/\s+/g, " ").replace(/\?$/, "");
  if (!topic) return;
  if (
    topic.startsWith("PRJ-") &&
    /^(?:what (?:happens )?if we spend (?:another )?|can we afford (?:another )?)(?:\$|USD )[\d,.]+(?: million| thousand)?$|^(?:what percentage remains|have we spent more than half)$/i.test(
      q,
    )
  )
    return `${q} for ${topic}?`;
  if (topic.startsWith("CTR-")) {
    if (/^who (?:is the supplier|supplies it)$/i.test(q))
      return `Who is the supplier for ${topic}?`;
    if (/^what (?:is the|is its) (?:contract )?ceiling$/i.test(q))
      return `What is the contract ceiling for ${topic}?`;
    if (/^what (?:notice does it require|is the notice period)$/i.test(q))
      return `What notice does ${topic} require?`;
  }
  if (topic.startsWith("CR-")) {
    if (/^when was it approved$/i.test(q)) return `When was ${topic} approved?`;
    if (/^how much was approved(?: for it)?$/i.test(q))
      return `How much was approved for ${topic}?`;
  }
}
