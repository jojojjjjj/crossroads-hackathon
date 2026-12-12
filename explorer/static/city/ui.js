// Small shared DOM primitives. Text is inserted as a text node, including catalog data.
export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

const iconPaths = {
  map: 'M3 5.5 9 3l6 2.5L21 3v15.5L15 21l-6-2.5L3 21z M9 3v15.5 M15 5.5V21',
  library: 'M3 4h4v16H3z M9 4h4v16H9z M15 5l3-1 4 15-3 1z',
  results: 'M3 6h7l2 2h9v11H3z',
  search: 'M16 10a6 6 0 1 1-12 0 6 6 0 0 1 12 0 M14.5 14.5l5 5',
  back: 'm14 6-6 6 6 6',
  forward: 'm10 6 6 6-6 6',
  target: 'M19 12a7 7 0 1 1-14 0 7 7 0 0 1 14 0 M12 2v4 M12 18v4 M2 12h4 M18 12h4 M14 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
  help: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M9.4 9a2.7 2.7 0 0 1 5.3.7c0 2.1-2.7 2.1-2.7 4 M12 17h.01',
  close: 'm6 6 12 12 M18 6 6 18',
};

export function icon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '1.55');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  svg.classList.add('city-icon');
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', iconPaths[name] || '');
  svg.append(path);
  return svg;
}
