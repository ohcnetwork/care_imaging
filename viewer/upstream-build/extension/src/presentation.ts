import type { StackViewport, Types } from '@cornerstonejs/core';
import * as tools from '@cornerstonejs/tools';
import { validOutline } from './outline';
import { readWindow } from './imaging';

const markTools = {
  length: tools.LengthTool,
  angle: tools.AngleTool,
  ellipse: tools.EllipticalROITool,
  probe: tools.ProbeTool,
  arrow: tools.ArrowAnnotateTool,
};
type Kind = keyof typeof markTools;
type Annotation = tools.Types.Annotation;
type Point = [number, number];

type SavedMark = {
  kind: Kind;
  points: Point[];
  value?: number;
  unit?: 'mm' | 'px' | 'mm2' | 'px2' | 'deg' | 'HU' | '1';
  mean?: number;
  sd?: number;
  text?: string;
};
export type Presentation = {
  width: number;
  level: number;
  rotation: number;
  invert: boolean;
  zoom?: number;
  center?: Point;
  marks: SavedMark[];
  contour?: Point[];
};
const handles: Record<Kind, number> = { length: 2, angle: 3, ellipse: 4, probe: 1, arrow: 2 };
const kinds = Object.keys(markTools) as Kind[];
const numeric = (value: unknown, min: number, max: number): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value >= min && value <= max;
const point = (value: unknown) =>
  Array.isArray(value) && value.length === 2 && value.every(v => numeric(v, -100000, 100000));

/** Only accept known geometry. No serialized code, URLs, camera objects, tool
 * identifiers or caller-supplied statistics are installed in Cornerstone. */
export function validPresentation(p: Presentation) {
  return p && numeric(p.width, 2, 1000000) && numeric(p.level, -1000000, 1000000) &&
    [0, 90, 180, 270].includes(p.rotation) && typeof p.invert === 'boolean' &&
    (p.zoom == null || numeric(p.zoom, 0.01, 100)) && (p.center == null || point(p.center)) &&
    (p.contour === undefined || validOutline(p.contour)) &&
    Array.isArray(p.marks) && p.marks.length <= 32 && p.marks.every(mark =>
      mark && kinds.includes(mark.kind) && Array.isArray(mark.points) &&
      mark.points.length === handles[mark.kind] && mark.points.every(point) &&
      (mark.kind !== 'arrow' || (typeof mark.text === 'string' && !!mark.text.trim() && mark.text.length <= 64)));
}

function round(value: unknown) {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new Error('Incomplete measurement. Check the marked points and retry.');
  }
  return Number(value.toFixed(5));
}

// Index space is independent of camera position, orientation, pixel pitch and
// browser size. Pixel centers are zero-based (x = column, y = row).
function toIndex(viewport: StackViewport, world: Types.Point3): Point {
  const [x, y] = viewport.getImageData().imageData.worldToIndex(world);
  return [round(x), round(y)];
}

function geometry(viewport: StackViewport, annotation: Annotation) {
  const kind = kinds.find(k => markTools[k].toolName === annotation.metadata?.toolName);
  const points = annotation.data.handles?.points;
  if (!kind || points?.length !== handles[kind]) throw new Error('Finish the mark before saving.');
  const mark: SavedMark = { kind, points: points.map(p => toIndex(viewport, p)) };
  if (kind === 'arrow') mark.text = annotation.data.label;
  return mark;
}

function saveMark(viewport: StackViewport, annotation: Annotation): SavedMark {
  const mark = geometry(viewport, annotation);
  if (mark.kind === 'arrow') return mark;
  const stats = annotation.data.cachedStats?.['imageId:' + viewport.getCurrentImageId()];
  if (!stats) throw new Error('Wait for the measurements to load.');
  switch (mark.kind) {
    case 'length':
      return { ...mark, value: round(stats.length), unit: stats.unit === 'mm' ? 'mm' : 'px' };
    case 'angle':
      return { ...mark, value: round(stats.angle), unit: 'deg' };
    case 'ellipse':
      return { ...mark, value: round(stats.area), unit: stats.areaUnit === 'mm²' ? 'mm2' : 'px2',
        mean: round(stats.mean), sd: round(stats.stdDev) };
    case 'probe':
      return { ...mark, value: round(stats.value), unit: stats.modalityUnit === 'HU' ? 'HU' : '1' };
  }
}

export function readPresentation(viewport: StackViewport, annotations: Annotation[]): Presentation {
  const voi = readWindow(viewport);
  if (!voi) throw new Error('Wait for the display to load.');
  const presentation = {
    ...voi,
    rotation: ((Math.round(viewport.getRotation()) % 360) + 360) % 360,
    invert: !!viewport.getProperties().invert,
    zoom: round(viewport.getZoom()),
    center: toIndex(viewport, viewport.getCamera().focalPoint),
    marks: annotations.map(item => saveMark(viewport, item)),
  };
  if (!validPresentation(presentation)) throw new Error('Check the zoom level and use up to 32 marks per image.');
  return presentation;
}

/** Recalculate statistics from the currently authorized pixels. Adding a
 * figure never overwrites existing work in this viewer session. */
export function annotationsForView(viewport: StackViewport, saved: Presentation, existing: Annotation[]) {
  const image = viewport.getImageData().imageData;
  const current = existing.map(annotation => geometry(viewport, annotation));
  const additions: Annotation[] = [];
  for (const mark of saved.marks) {
    const duplicate = current.findIndex(other =>
      other.kind === mark.kind && other.text === mark.text &&
      other.points.every(([x, y], i) =>
        Math.abs(x - mark.points[i][0]) < 0.01 && Math.abs(y - mark.points[i][1]) < 0.01));
    if (duplicate >= 0) {
      current.splice(duplicate, 1);
      continue;
    }
    const points = mark.points.map(([x, y]) => Array.from(image.indexToWorld([x, y, 0])));
    const tool = markTools[mark.kind];
    additions.push(tool.createAnnotationForViewport(viewport, {
      highlighted: false,
      metadata: { toolName: tool.toolName, referencedImageId: viewport.getCurrentImageId() },
      data: { handles: { points }, label: mark.kind === 'arrow' ? mark.text : '' },
    }));
  }
  return additions;
}
