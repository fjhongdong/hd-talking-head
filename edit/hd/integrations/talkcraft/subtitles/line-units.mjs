// ICU words are not always reading units: e.g. "两 / 件 / 事" is one short phrase.
// Keep a quantity/classifier and its immediately following Chinese word together.
export const wordUnits = (text, protectedPhrases = []) => {
  const segments = [...new Intl.Segmenter('zh', {granularity: 'word'}).segment(text)];
  const protectedRanges = [...text.matchAll(/《[^《》\r\n]+》/gu)]
    .map((match) => ({start: match.index, end: match.index + match[0].length}));
  for (const term of text.matchAll(/[A-Za-z0-9]+(?:[._:/-][A-Za-z0-9]+)+/gu)) {
    protectedRanges.push({start: term.index, end: term.index + term[0].length});
  }
  // ICU can return “也有 / 人” and “就有 / 可能”. These are single
  // reading units even when an existing ICU word contains their first half.
  for (const phrase of text.matchAll(/是不是|有没有|能不能|会不会|可不可以|要不要|要是|有(?:人|可能)/gu)) {
    protectedRanges.push({start: phrase.index, end: phrase.index + phrase[0].length});
  }
  const connectors = new Set(['又', '再', '也', '都', '还', '就', '才', '和', '或', '但', '而', '却', '是', '要', '会', '能', '让', '把', '被', '在', '有', '不']);
  for (let index = 0; index < segments.length - 1; index++) {
    const first = segments[index];
    const second = segments[index + 1];
    // Aspect and sentence-final particles belong to the preceding word,
    // rather than the beginning of the next line or subtitle card.
    if (first.isWordLike && /^\p{Script=Han}+$/u.test(first.segment)
        && /^(?:了|着|呢|吗|吧|啊|呀|嘛|啦|呗|哦|哇)$/u.test(second.segment)) {
      protectedRanges.push({start: first.index, end: second.index + second.segment.length});
    }
    if (first.isWordLike && /^\p{Script=Han}+$/u.test(first.segment)
        && !connectors.has(first.segment)
        && /^(?:上|下|出|入|进|回|起|开|走|掉|完|好|住|到)$/u.test(second.segment)) {
      protectedRanges.push({start: first.index, end: second.index + second.segment.length});
    }
    if (/^(?:最|更|很|太|挺)$/u.test(first.segment)
        && second.isWordLike && /^\p{Script=Han}{1,2}$/u.test(second.segment)
        && !connectors.has(second.segment)) {
      protectedRanges.push({start: first.index, end: second.index + second.segment.length});
    }
    if (/^(?:总|还|仍|就|才|也|只|都|却)$/u.test(first.segment)
        && /^(?:有|会|能|要|是|可以|需要)$/u.test(second.segment)) {
      protectedRanges.push({start: first.index, end: second.index + second.segment.length});
    }
    if (/^(?:给|替|帮|为)$/u.test(first.segment) && second.segment === '自己') {
      const object = segments[index + 2];
      if (object?.isWordLike && /^\p{Script=Han}+$/u.test(object.segment) && !connectors.has(object.segment)) {
        protectedRanges.push({start: first.index, end: object.index + object.segment.length});
      }
    }
  }
  const quantities = /(?:第?[零〇一二两三四五六七八九十百千万亿几数]+|\d+(?:\.\d+)?|[这那哪每各某])[个件份项种次遍条张本位家台套步段页句笔名只块杯瓶幅篇场所座辆封首门类组批]/gu;
  const matches = [...text.matchAll(quantities)];
  for (let index = 0; index < segments.length - 1; index++) {
    const modifier = segments[index];
    if (!modifier.segment.endsWith('的')) continue;
    const left = modifier.segment === '的' ? segments[index - 1] : modifier;
    const right = segments[index + 1];
    if (!left?.isWordLike || !right.isWordLike || connectors.has(left.segment)
        || connectors.has(right.segment) || matches.some((match) =>
          match.index === left.index && match[0] === left.segment)) continue;
    // A demonstrative starts a new noun phrase: “最熟的 / 那件麻烦事”.
    // Keep the modifier intact without swallowing the complete object.
    if (matches.some((match) => match.index === right.index)) {
      protectedRanges.push({start: left.index, end: modifier.index + modifier.segment.length});
      continue;
    }
    // Include the possessor in “你脑子的音乐”, without consuming the previous
    // action, connector or another clause. Confirmed longer phrases are explicit.
    const possessor = segments[(modifier.segment === '的' ? index - 1 : index) - 1];
    const start = possessor && /^(?:我|你|您|他|她|它|我们|你们|他们|她们|它们|自己)$/u.test(possessor.segment)
      ? possessor.index : left.index;
    protectedRanges.push({start, end: right.index + right.segment.length});
  }
  for (const phrase of protectedPhrases) {
    if (!phrase) continue;
    let start = text.indexOf(phrase);
    while (start !== -1) {
      protectedRanges.push({start, end: start + phrase.length});
      start = text.indexOf(phrase, start + phrase.length);
    }
  }
  for (let index = 0; index < matches.length; index++) {
    const first = matches[index];
    let end = first.index + first[0].length;
    let next = index + 1;
    while (next < matches.length && matches[next].index === end && matches[next][0] === first[0]) {
      end += matches[next][0].length;
      next++;
    }
    if (next > index + 1) protectedRanges.push({start: first.index, end});
    index = next - 1;
  }
  for (const match of matches) {
    const prefixEnd = match.index + match[0].length;
    const containing = segments.find(({index, segment}) => index < prefixEnd && index + segment.length > prefixEnd);
    const next = segments.find(({index}) => index === prefixEnd);
    // Keep clear connectors/modifiers outside the quantity. This only declines
    // extra glue; ICU words remain intact, without trying to infer noun phrases.
    const continuation = next && (
      /^(?:又|再|也|都|还|就|才)/u.test(next.segment)
      || /^(?:很|太|更|最|挺|非常|比较|相当|特别)/u.test(next.segment)
      || matches.some((other) => other !== match && (
        other.index === prefixEnd || other.index + other[0].length === match.index
      ))
    );
    const end = containing ? containing.index + containing.segment.length
      : !continuation && next?.isWordLike && /^\p{Script=Han}+$/u.test(next.segment)
        ? next.index + next.segment.length : prefixEnd;
    protectedRanges.push({start: match.index, end});
  }
  let start = 0;
  return segments.map(({index, segment}) => index + segment.length)
    .filter((end) => !protectedRanges.some((range) => end > range.start && end < range.end))
    .map((end) => {
      const unit = {start, end};
      start = end;
      return unit;
    });
};

// Browser balancing uses the same reading units as cue partitioning.
export const lineUnits = (text, emphasis = null, protectedPhrases = []) => {
  const ends = wordUnits(text, protectedPhrases).map(({end}) => end)
    .filter((end) => end === text.length || (
      !(emphasis && end > emphasis.text_start && end < emphasis.text_end)
      && !/[\p{Ps}\p{Pi}]$/u.test(text.slice(0, end))
      && !/^[\p{Pe}\p{Pf}、。，．！？：；,.!?:;…]/u.test(text.slice(end))
    ));
  let start = 0;
  return ends.map((end) => {
    const unit = {start, end};
    start = end;
    return unit;
  });
};
