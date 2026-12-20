import { eventTarget, getEnabledElement, type StackViewport } from '@cornerstonejs/core';
import * as tools from '@cornerstonejs/tools';
import { annotationsForView, type Presentation } from './presentation';

// In 5.6.8 ProbeTool uses the stack index as the voxel's Z coordinate. Every stack
// image here has its own one-slice buffer. Keep the stack index for display but
// sample plane zero of the referenced image, including on slices after the first.
class StackProbeTool extends tools.ProbeTool {
  override _calculateCachedStats(...args: Parameters<tools.ProbeTool['_calculateCachedStats']>) {
    const cache = super._calculateCachedStats(...args);
    const target = 'imageId:' + args[0].metadata.referencedImageId;
    const stats = cache[target];
    if (stats?.index?.[2] > 0 && stats.value === undefined) {
      const image = this.getTargetImageData(target);
      if (image?.dimensions[2] === 1) {
        stats.value = image.voxelManager?.getAtIJK(stats.index[0], stats.index[1], 0);
      }
    }
    return cache;
  }
}

export const MARK_TOOLS = [
  tools.LengthTool, tools.AngleTool, tools.EllipticalROITool, StackProbeTool, tools.ArrowAnnotateTool,
];

export type Mark = {
  id: string;
  tool: string;
  label: string;
  value: string;
  detail: string;
  index: number;
  selected: boolean;
};

type Annotation = tools.Types.Annotation;
type Stats = tools.Types.CachedStats;
type Undo = () => void;
const { state, selection } = tools.annotation;
const { Events } = tools.Enums;
const labels = new Map([
  [tools.LengthTool.toolName, 'Length'],
  [tools.AngleTool.toolName, 'Angle'],
  [tools.EllipticalROITool.toolName, 'Elliptical ROI'],
  [tools.ProbeTool.toolName, 'Probe'],
  [tools.ArrowAnnotateTool.toolName, 'Arrow'],
]);

function format(value: unknown, unit: unknown = ''): string {
  if (Array.isArray(value)) {
    return value.map((v, i) => format(v, Array.isArray(unit) ? unit[i] : unit)).join(' / ');
  }
  if (typeof value !== 'number' || !Number.isFinite(value)) return '';
  const number = Number(value.toFixed(2)).toString();
  return typeof unit === 'string' && unit ? number + (unit === '°' ? '' : ' ') + unit : number;
}

function describe(tool: string, stats: Stats) {
  let value = '';
  let detail = '';
  if (tool === tools.LengthTool.toolName) {
    value = format(stats.length, stats.unit);
  } else if (tool === tools.AngleTool.toolName) {
    value = format(stats.angle, '°');
  } else if (tool === tools.EllipticalROITool.toolName) {
    value = format(stats.area, stats.areaUnit);
    const mean = format(stats.mean, stats.modalityUnit);
    const sd = format(stats.stdDev, stats.modalityUnit);
    detail = [mean && 'Mean ' + mean, sd && 'SD ' + sd].filter(Boolean).join(' · ');
  } else if (tool === tools.ProbeTool.toolName) {
    value = format(stats.value, stats.modalityUnit);
    const point = stats.index as ArrayLike<number> | undefined;
    if (point && Number.isFinite(point[0]) && Number.isFinite(point[1])) {
      detail = 'X ' + point[0] + ' · Y ' + point[1];
    }
  }
  return { value: value || 'Unavailable', detail };
}

/** In-memory only. Never use global Cornerstone undo, which can switch to an unrelated stack. */
export function createMarks(
  element: HTMLDivElement,
  onChange: (marks: Mark[], canUndo: boolean) => void,
) {
  const histories = new Map<string, Undo[]>();
  const finished = new WeakSet(state.getAllAnnotations());
  let cancelling = false;
  let history: Undo[] = [];
  let indices = new Map<string, number>();
  let frame = 0;
  let previous = '';
  let disposed = false;

  function belongs(annotation?: Annotation) {
    return annotation?.annotationUID && labels.has(annotation.metadata?.toolName ?? '') &&
      indices.has(annotation.metadata?.referencedImageId ?? '');
  }

  function current() {
    return state.getAllAnnotations().filter(item => belongs(item) && finished.has(item));
  }

  function publish() {
    frame = 0;
    if (disposed) return;
    const marks = current().map(annotation => {
      const id = annotation.annotationUID!;
      const { toolName: tool, referencedImageId } = annotation.metadata!;
      const imageId = referencedImageId!;
      // Only report statistics computed for this exact image, never a volume or adjacent frame.
      const cache = annotation.data.cachedStats as Record<string, Stats> | undefined;
      return {
        id, tool, label: labels.get(tool)!, index: indices.get(imageId)!,
        selected: selection.isAnnotationSelected(id),
        ...(tool === tools.ArrowAnnotateTool.toolName
          ? { value: annotation.data.label, detail: '' }
          : describe(tool, cache?.['imageId:' + imageId] ?? {})),
      };
    }).sort((a, b) => a.index - b.index);
    const signature = JSON.stringify([marks, history.length]);
    if (previous !== signature) {
      previous = signature;
      onChange(marks, history.length > 0);
    }
  }

  function schedule() {
    if (!disposed && !frame) frame = requestAnimationFrame(publish);
  }

  function redraw() {
    tools.utilities.triggerAnnotationRender(element);
    schedule();
  }

  function remember(undo: Undo) {
    history.push(undo);
    if (history.length > 50) history.shift();
    schedule();
  }

  function erase(id: string) {
    if (!belongs(state.getAnnotation(id))) return;
    selection.deselectAnnotation(id);
    state.removeAnnotation(id);
  }

  function remove(items: Annotation[]) {
    if (!items.length) return;
    items.forEach(item => erase(item.annotationUID!));
    remember(() => {
      for (const item of items) {
        if (belongs(item) && !state.getAnnotation(item.annotationUID!)) {
          item.highlighted = false;
          state.addAnnotation(item, element);
        }
      }
    });
    redraw();
  }

  function completed(event: Event) {
    const { annotation } = (event as CustomEvent<{ annotation: Annotation }>).detail;
    const id = annotation.annotationUID;
    finished.add(annotation);
    if (!cancelling && id && belongs(annotation) && state.getAnnotation(id)) remember(() => erase(id));
  }

  // Cornerstone emits a completion event even when cancelling a partly drawn angle or line.
  function cancel() {
    const draft = state.getAllAnnotations().find(item => belongs(item) && !finished.has(item));
    if (!draft || !getEnabledElement(element)) return false;
    cancelling = true;
    try {
      tools.cancelActiveManipulations(element);
      erase(draft.annotationUID!);
      redraw();
    } finally {
      cancelling = false;
    }
    return true;
  }

  // A drag can emit many asynchronous stats updates. Save a single edit per gesture.
  function snapshot(item: Annotation) {
    return {
      item,
      handles: structuredClone(item.data.handles),
      cachedStats: { ...item.data.cachedStats },
    };
  }
  let before: ReturnType<typeof snapshot>[] = [];
  function beginEdit() {
    before = current().map(snapshot);
  }
  function endEdit() {
    for (const { item, handles, cachedStats } of before) {
      if (JSON.stringify(handles?.points) === JSON.stringify(item.data.handles?.points)) continue;
      remember(() => {
        if (!belongs(item) || state.getAnnotation(item.annotationUID!) !== item) return;
        if (handles) handles.activeHandleIndex = null;
        Object.assign(item.data, { handles, cachedStats });
        item.invalidated = true;
      });
    }
    before = [];
  }

  const changes = [
    Events.ANNOTATION_MODIFIED, Events.ANNOTATION_REMOVED, Events.ANNOTATION_SELECTION_CHANGE,
  ];
  const starts = [Events.MOUSE_DOWN, Events.TOUCH_START];
  const ends = [Events.MOUSE_UP, Events.MOUSE_CLICK, Events.TOUCH_END, Events.TOUCH_TAP];
  changes.forEach(type => eventTarget.addEventListener(type, schedule));
  eventTarget.addEventListener(Events.ANNOTATION_COMPLETED, completed);
  element.addEventListener(Events.ANNOTATION_RENDERED, schedule);
  starts.forEach(type => element.addEventListener(type, beginEdit, true));
  ends.forEach(type => element.addEventListener(type, endEdit, true));

  return {
    cancel,
    setSeries(imageIds: string[]) {
      cancel();
      before = [];
      indices = new Map(imageIds.map((id, index) => [id, index]));
      const key = imageIds[0];
      history = histories.get(key) ?? [];
      if (key) histories.set(key, history);
      if (frame) cancelAnimationFrame(frame);
      publish();
    },
    select(id: string) {
      if (!belongs(state.getAnnotation(id))) return;
      cancel();
      selection.setAnnotationSelected(id);
      redraw();
    },
    remove(id: string) {
      const item = state.getAnnotation(id);
      if (belongs(item)) remove([item]);
    },
    label(id: string, text: string) {
      const item = state.getAnnotation(id);
      if (!belongs(item) || item.metadata?.toolName !== tools.ArrowAnnotateTool.toolName) return;
      const label = text.trim().slice(0, 64);
      const previous = item.data.label;
      if (!label || label === previous) return;
      item.data.label = label;
      remember(() => { item.data.label = previous; });
      redraw();
    },
    restore(viewport: StackViewport, presentation: Presentation) {
      const imageId = viewport.getCurrentImageId();
      if (!indices.has(imageId)) throw new Error('The source image is unavailable.');
      const additions = annotationsForView(viewport, presentation,
        current().filter(item => item.metadata.referencedImageId === imageId));
      for (const item of additions) {
        state.addAnnotation(item, element);
        finished.add(item);
      }
      if (additions.length) remember(() => additions.forEach(item => erase(item.annotationUID!)));
      redraw();
    },
    clear() {
      cancel();
      remove(current());
    },
    undo() {
      if (cancel()) return;
      const action = history.pop();
      if (!action) return;
      action();
      redraw();
    },
    dispose() {
      disposed = true;
      if (frame) cancelAnimationFrame(frame);
      changes.forEach(type => eventTarget.removeEventListener(type, schedule));
      eventTarget.removeEventListener(Events.ANNOTATION_COMPLETED, completed);
      element.removeEventListener(Events.ANNOTATION_RENDERED, schedule);
      starts.forEach(type => element.removeEventListener(type, beginEdit, true));
      ends.forEach(type => element.removeEventListener(type, endEdit, true));
      before = [];
      indices.clear();
      histories.clear();
      history = [];
    },
  };
}
