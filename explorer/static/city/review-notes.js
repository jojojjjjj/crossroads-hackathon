// Source notes come from the reviewed library record. Published paper text has its own reader.
const han = /\p{Script=Han}/u;

export function reviewNotes(ctx, original, displayed) {
  const source = [original ?? displayed].flat().filter(Boolean);
  const edition = [displayed].flat().filter(Boolean);
  const fragment = document.createDocumentFragment();
  if (!source.length || ctx.lang !== 'en') return fragment;

  const translations = new Set(source.filter((text, i) => han.test(text) && edition[i] && edition[i] !== text));
  const untranslated = source.some((text, i) => han.test(text) && text === edition[i]);
  if (translations.size) {
    const details = document.createElement('details');
    details.className = 'review-provenance';
    const summary = document.createElement('summary');
    summary.textContent = 'English translation · View Chinese review note';
    details.append(summary);
    for (const text of translations) {
      const para = document.createElement('p');
      para.lang = 'zh-CN';
      para.textContent = text;
      details.append(para);
    }
    const attribution = document.createElement('small');
    attribution.textContent = 'Translation source · Crossroads English research glossary';
    details.append(attribution);
    fragment.append(details);
  }
  if (untranslated) {
    const label = document.createElement('small');
    label.className = 'review-original-language';
    label.textContent = 'Original review note · Chinese';
    fragment.append(label);
  }
  return fragment;
}
