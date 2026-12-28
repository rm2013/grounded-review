import React from 'react';
import { fmt } from '../format.js';
import { PR_CHART, placePrAnnotations } from '../chartLayout.js';

const W = PR_CHART.W;
const H = PR_CHART.H;
const M = { left: PR_CHART.left, right: PR_CHART.right, top: PR_CHART.top, bottom: PR_CHART.bottom };
const PW = W - M.left - M.right;
const PH = H - M.top - M.bottom;

function sx(value) {
  return M.left + Math.max(0, Math.min(1, Number(value))) * PW;
}
function sy(value) {
  return M.top + (1 - Math.max(0, Math.min(1, Number(value)))) * PH;
}

function prepared(curve, key) {
  if (!curve || !curve.points) return [];
  return curve.points
    .filter((p) => p.precision !== null && p.recall !== null)
    .map((p) => ({ ...p, curve: key }))
    .sort((a, b) => a.recall - b.recall || a.threshold - b.threshold);
}

function polyline(points) {
  return points.map((p) => `${sx(p.recall).toFixed(2)},${sy(p.precision).toFixed(2)}`).join(' ');
}

function currentPoint(curve) {
  if (!curve || !curve.points) return null;
  return curve.points.find((p) => Math.abs(p.threshold - curve.current_threshold) < 1e-9) || null;
}

export default function PrCurve({ baseline, after }) {
  if (!baseline || !after) return null;
  const basePts = prepared(baseline, 'baseline');
  const afterPts = prepared(after, 'after');
  const baseCurrent = currentPoint(baseline);
  const afterCurrent = currentPoint(after);
  const floor = after.non_r4_recall_floor;
  const annotations = placePrAnnotations(
    [
      baseCurrent
        ? {
            id: 'baseline',
            text: `baseline @ ${baseline.current_threshold.toFixed(2)}`,
            recall: baseCurrent.recall,
            precision: baseCurrent.precision,
            prefer: 'above',
          }
        : null,
      afterCurrent
        ? {
            id: 'current',
            text: `live @ ${after.current_threshold.toFixed(2)}: P ${fmt(afterCurrent.precision, 2)}, R ${fmt(afterCurrent.recall, 2)}`,
            recall: afterCurrent.recall,
            precision: afterCurrent.precision,
            prefer: 'above',
          }
        : null,
    ].filter(Boolean),
  );
  const annotationById = Object.fromEntries(annotations.map((a) => [a.id, a]));
  const floorNearRight = floor !== null && floor !== undefined && floor > 0.7;

  return (
    <div className="pr-curve-card">
      <div className="chart-legend">
        <span className="legend-item"><i className="swatch swatch-baseline" /> Baseline (before learning)</span>
        <span className="legend-item"><i className="swatch swatch-after" /> Live after learning</span>
        <span className="legend-item"><i className="swatch swatch-current" /> Selected threshold: baseline {baseline.current_threshold.toFixed(2)} / live {after.current_threshold.toFixed(2)} (chosen on learning split)</span>
        <span className="legend-item"><i className="swatch swatch-floor" /> Non-R4 recall floor ({fmt(floor, 2)})</span>
      </div>
      <svg
        className="pr-chart"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label="Precision-recall curve for routing by confidence threshold"
      >
        <title>Routing precision-recall curve by confidence threshold</title>
        <rect x={M.left} y={M.top} width={PW} height={PH} className="chart-bg" />
        {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
          <g key={`grid-${tick}`}>
            <line x1={sx(tick)} x2={sx(tick)} y1={M.top} y2={M.top + PH} className="grid-line" />
            <line x1={M.left} x2={M.left + PW} y1={sy(tick)} y2={sy(tick)} className="grid-line" />
            <text x={sx(tick)} y={M.top + PH + 22} textAnchor="middle" className="axis-tick">{tick.toFixed(2)}</text>
            <text x={M.left - 12} y={sy(tick) + 4} textAnchor="end" className="axis-tick">{tick.toFixed(2)}</text>
          </g>
        ))}
        <text x={M.left + PW / 2} y={H - 14} textAnchor="middle" className="axis-label">Recall (share of problem records routed)</text>
        <text
          x={18}
          y={M.top + PH / 2}
          textAnchor="middle"
          transform={`rotate(-90 18 ${M.top + PH / 2})`}
          className="axis-label"
        >
          Precision (share routed that are problem records)
        </text>

        {floor !== null && floor !== undefined ? (
          <g>
            <line
              x1={sx(floor)} x2={sx(floor)} y1={M.top} y2={M.top + PH}
              className="chart-floor-line"
            />
            <text
              x={sx(floor) + (floorNearRight ? -6 : 6)}
              y={M.top + 16}
              textAnchor={floorNearRight ? 'end' : 'start'}
              className="chart-annotation"
            >
              non-R4 recall floor {fmt(floor, 2)}
            </text>
          </g>
        ) : null}

        <polyline points={polyline(basePts)} className="chart-line chart-line-baseline" />
        <polyline points={polyline(afterPts)} className="chart-line chart-line-after" />

        {basePts.map((p, i) => (
          <circle key={`b-${i}`} cx={sx(p.recall)} cy={sy(p.precision)} r="4.5" className="chart-dot chart-dot-baseline">
            <title>Baseline threshold {p.threshold}: precision {fmt(p.precision)}, recall {fmt(p.recall)}</title>
          </circle>
        ))}
        {afterPts.map((p, i) => (
          <circle key={`a-${i}`} cx={sx(p.recall)} cy={sy(p.precision)} r="4.5" className="chart-dot chart-dot-after">
            <title>After threshold {p.threshold}: precision {fmt(p.precision)}, recall {fmt(p.recall)}</title>
          </circle>
        ))}

        {baseCurrent ? (
          <g>
            <circle cx={sx(baseCurrent.recall)} cy={sy(baseCurrent.precision)} r="9" className="chart-current-ring chart-current-baseline" />
            <text
              x={annotationById.baseline?.x}
              y={annotationById.baseline?.y}
              textAnchor={annotationById.baseline?.textAnchor}
              className="chart-annotation chart-annotation-baseline"
            >
              {`baseline @ ${baseline.current_threshold.toFixed(2)}`}
            </text>
          </g>
        ) : null}
        {afterCurrent ? (
          <g>
            <circle cx={sx(afterCurrent.recall)} cy={sy(afterCurrent.precision)} r="9" className="chart-current-ring chart-current-after" />
            <text
              x={annotationById.current?.x}
              y={annotationById.current?.y}
              textAnchor={annotationById.current?.textAnchor}
              className="chart-annotation chart-annotation-after"
            >
              {`live @ ${after.current_threshold.toFixed(2)}: P ${fmt(afterCurrent.precision, 2)}, R ${fmt(afterCurrent.recall, 2)}`}
            </text>
          </g>
        ) : null}
      </svg>
      <p className="chart-caption">{after.caption}</p>
      <div className="table-wrap" tabIndex={0}>
        <table className="data-table compact-table">
          <thead>
            <tr>
              <th>Threshold</th>
              <th>Baseline P</th>
              <th>Baseline R</th>
              <th>After P</th>
              <th>After R</th>
              <th>After TP / FP / FN</th>
            </tr>
          </thead>
          <tbody>
            {after.points.map((p) => {
              const b = baseline.points.find((x) => Math.abs(x.threshold - p.threshold) < 1e-9);
              const isCurrent = Math.abs(p.threshold - after.current_threshold) < 1e-9;
              return (
                <tr key={p.threshold} className={isCurrent ? 'row-current' : ''}>
                  <td><strong>{p.threshold.toFixed(2)}</strong>{isCurrent ? ' (current)' : ''}</td>
                  <td>{b ? fmt(b.precision) : 'undefined'}</td>
                  <td>{b ? fmt(b.recall) : 'undefined'}</td>
                  <td>{fmt(p.precision)}</td>
                  <td>{fmt(p.recall)}</td>
                  <td>{p.tp} / {p.fp} / {p.fn}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
