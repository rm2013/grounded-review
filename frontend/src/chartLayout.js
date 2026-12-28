/**
 * Placement helpers for the routing precision-recall chart.
 *
 * Annotations must stay inside the plot area and must not overlap each other
 * or run off the right edge when the point is near recall 1.0.
 */
export const PR_CHART = {
  W: 720,
  H: 400,
  left: 62,
  right: 28,
  top: 26,
  bottom: 62,
};
PR_CHART.plotWidth = PR_CHART.W - PR_CHART.left - PR_CHART.right;
PR_CHART.plotHeight = PR_CHART.H - PR_CHART.top - PR_CHART.bottom;

function clamp01(value) {
  const n = Number(value);
  if (Number.isNaN(n)) return 0;
  return Math.max(0, Math.min(1, n));
}

export function prSx(value) {
  return PR_CHART.left + clamp01(value) * PR_CHART.plotWidth;
}

export function prSy(value) {
  return PR_CHART.top + (1 - clamp01(value)) * PR_CHART.plotHeight;
}

export function estimateTextWidth(text, charWidth = 6.2) {
  return String(text || '').length * charWidth;
}

function boxesOverlap(a, b, padding = 3) {
  return !(
    a.right + padding <= b.left ||
    b.right + padding <= a.left ||
    a.bottom + padding <= b.top ||
    b.bottom + padding <= a.top
  );
}

function makeCandidate(item, side, vertical) {
  const px = prSx(item.recall);
  const py = prSy(item.precision);
  const width = estimateTextWidth(item.text);
  const height = 12;
  const anchor = side === 'left' ? 'end' : 'start';
  let x = px + (side === 'left' ? -12 : 10);
  let y = py + (vertical === 'above' ? -12 : 20);

  const minX = PR_CHART.left + 6;
  const maxX = PR_CHART.left + PR_CHART.plotWidth - 6;
  const minY = PR_CHART.top + 12;
  const maxY = PR_CHART.top + PR_CHART.plotHeight - 6;
  y = Math.max(minY, Math.min(maxY, y));

  // Keep the whole estimated text box inside the plot horizontally.
  if (anchor === 'end') {
    x = Math.max(x, minX + width);
    x = Math.min(x, maxX);
  } else {
    x = Math.min(x, maxX - width);
    x = Math.max(x, minX);
  }

  const left = anchor === 'end' ? x - width : x;
  const right = anchor === 'end' ? x : x + width;
  return {
    x,
    y,
    textAnchor: anchor,
    side,
    vertical,
    box: { left, right, top: y - height, bottom: y + 2 },
  };
}

/**
 * Place annotations inside the plot without overlap.
 * Each item: { id, text, recall, precision, prefer?: 'above'|'below' }.
 */
export function placePrAnnotations(items) {
  const placed = [];
  const placedBoxes = [];

  for (const item of items || []) {
    const nearRight = clamp01(item.recall) >= 0.62;
    const primarySide = nearRight ? 'left' : 'right';
    const secondarySide = nearRight ? 'right' : 'left';
    const primaryVertical = item.prefer === 'below' ? 'below' : 'above';
    const secondaryVertical = primaryVertical === 'above' ? 'below' : 'above';
    const candidates = [
      makeCandidate(item, primarySide, primaryVertical),
      makeCandidate(item, primarySide, secondaryVertical),
      makeCandidate(item, secondarySide, primaryVertical),
      makeCandidate(item, secondarySide, secondaryVertical),
    ];
    const chosen =
      candidates.find((cand) => !placedBoxes.some((box) => boxesOverlap(cand.box, box))) ||
      candidates[0];

    // Last resort: if every side overlapped, shift vertically away from boxes.
    let finalCand = chosen;
    let guard = 0;
    while (
      placedBoxes.some((box) => boxesOverlap(finalCand.box, box)) &&
      guard < 6
    ) {
      guard += 1;
      const dy = primaryVertical === 'above' ? -14 : 14;
      const nextY = finalCand.y + dy;
      if (nextY < PR_CHART.top + 12 || nextY > PR_CHART.top + PR_CHART.plotHeight - 6) break;
      finalCand = {
        ...finalCand,
        y: nextY,
        box: { ...finalCand.box, top: nextY - 12, bottom: nextY + 2 },
      };
    }
    placedBoxes.push(finalCand.box);
    placed.push({
      id: item.id,
      x: finalCand.x,
      y: finalCand.y,
      textAnchor: finalCand.textAnchor,
      box: finalCand.box,
    });
  }
  return placed;
}
