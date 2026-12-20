import * as core from '@cornerstonejs/core';
import * as tools from '@cornerstonejs/tools';
import { wadors } from '@cornerstonejs/dicom-image-loader';
import { isProjection, spacingInfo } from './profile';

export const tag = (dataset, key, fallback: unknown = '') => dataset?.[key]?.Value?.[0] ?? fallback;
export const clamp = (n, min, max) => Math.min(max, Math.max(min, n));
export const navigation = [tools.WindowLevelTool, tools.PanTool, tools.ZoomTool, tools.StackScrollTool];

export function bindTools(group, toolClasses, active) {
  const { Primary, Auxiliary, Secondary, Wheel } = tools.Enums.MouseBindings;
  const extra = { Pan: Auxiliary, Zoom: Secondary, StackScroll: Wheel };
  for (const { toolName } of toolClasses) {
    group.setToolPassive(toolName, { removeAllBindings: true });
  }
  for (const { toolName } of toolClasses) {
    const bindings = [];
    if (active === toolName) bindings.push({ mouseButton: Primary }, { numTouchPoints: 1 });
    if (extra[toolName]) bindings.push({ mouseButton: extra[toolName] });
    if (toolName === 'Zoom') bindings.push({ numTouchPoints: 2 });
    if (bindings.length) group.setToolActive(toolName, { bindings });
  }
}

export function dicomWindow(instance) {
  const width = Number(tag(instance, '00281051', NaN));
  const level = Number(tag(instance, '00281050', NaN));
  return width >= 1 && Number.isFinite(width) && Number.isFinite(level) ? { width, level } : null;
}

export function readWindow(viewport) {
  const { voiRange } = viewport.getProperties();
  if (!voiRange) return null;
  const { windowWidth, windowCenter } = core.utilities.windowLevel.toWindowLevel(voiRange.lower, voiRange.upper);
  return { width: Math.round(windowWidth), level: Math.round(windowCenter) };
}

export function writeWindow(viewport, { width, level }, invert) {
  viewport.setProperties({ voiRange: core.utilities.windowLevel.toLowHighRange(Math.max(2, width), level), invert });
  viewport.render();
}

export function directions(viewport) {
  const { viewUp: up, viewPlaneNormal: normal } = viewport.getCamera();
  const right = up.map((_, i) => up[(i+1)%3] * normal[(i+2)%3] - up[(i+2)%3] * normal[(i+1)%3]);
  const { getOrientationStringLPS: label, invertOrientationStringLPS: opposite } = tools.utilities.orientation;
  const top = label(up), end = label(right);
  return { top, right: end, bottom: opposite(top), left: opposite(end) };
}

// Match corresponding slices between reconstructions only in the same DICOM
// frame of reference. Unrelated series open at their own starting position.
export function initialSlice(instances, previous) {
  const frame = tag(previous, '00200052');
  const position = previous?.['00200032']?.Value;
  const orientation = previous?.['00200037']?.Value;
  if (frame && position?.length === 3 && orientation?.length === 6) {
    const match = (values, reference) => values?.length === reference.length &&
      values.every((n, i) => Math.abs(Number(n) - Number(reference[i])) < 0.001);
    const index = instances.findIndex(instance => tag(instance, '00200052') === frame
      && match(instance['00200032']?.Value, position) && match(instance['00200037']?.Value, orientation));
    if (index >= 0) return index;
  }
  return instances.length > 16 ? Math.floor(instances.length / 2) : 0;
}

// Cornerstone considers absent position or orientation to mean unknown
// spacing. A calibrated projection may legitimately omit both. Keep the
// original DICOM metadata for overlays and change only its 2D renderer model.
export function projectionPlane(type, imageId) {
  if (typeof imageId !== 'string' || !imageId.startsWith('wadors:') ||
      (type !== 'imagePlaneModule' && type !== 'calibratedPixelSpacing')) return;
  const data = wadors.metaDataManager.get(imageId);
  if (!data || !isProjection(tag(data, '00080060'))) return;
  const { calibrated, ratio } = spacingInfo(data);
  if (type === 'calibratedPixelSpacing') {
    if (!calibrated) return {
      type: core.Enums.CalibrationTypes.UNCALIBRATED, rowPixelSpacing: 1, columnPixelSpacing: 1,
    };
    return;
  }
  const plane = wadors.metaData.metaDataProvider(type, imageId);
  return {
    ...plane,
    // Prevent an absent FrameOfReferenceUID from grouping unrelated images.
    frameOfReferenceUID: tag(data, '00200052') || imageId,
    usingDefaultValues: !calibrated,
    ...(!calibrated && { rowPixelSpacing: ratio, columnPixelSpacing: 1 }),
  };
}

// Projection radiographs commonly carry Patient Orientation (0020,0020)
// rather than a 3D patient transform. Follow actual canvas rotation and never
// label a renderer fallback orientation as a patient direction.
export function stackDirections(viewport, instance): Record<string, string> {
  if (instance?.['00200037']?.Value?.length === 6) return directions(viewport);
  const orientation = instance?.['00200020']?.Value;
  if (orientation?.length !== 2 || !orientation.every(v => /^[APRLHF]{1,3}$/.test(v))) return {};
  const { imageData } = viewport.getImageData();
  const canvas = (x, y) => viewport.worldToCanvas(imageData.indexToWorld([x, y, 0]));
  const origin = canvas(0, 0);
  const result: Record<string, string> = {};
  const opposite = tools.utilities.orientation.invertOrientationStringLPS;
  for (const [i, end] of [canvas(1, 0), canvas(0, 1)].entries()) {
    const [dx, dy] = end.map((v, k) => v - origin[k]);
    const [plus, minus] = Math.abs(dx) > Math.abs(dy)
      ? dx > 0 ? ['right', 'left'] : ['left', 'right']
      : dy > 0 ? ['bottom', 'top'] : ['top', 'bottom'];
    result[plus] = orientation[i];
    result[minus] = opposite(orientation[i]);
  }
  return result;
}
