import type { StackViewport } from '@cornerstonejs/core';
import * as tools from '@cornerstonejs/tools';
import { stackDirections, readWindow } from './imaging';
import { spacingInfo } from './profile';
import { readPresentation } from './presentation';

type Series = {
  modality: string;
  number: number;
  ids: string[];
  instances: Record<string, { Value?: unknown[] }>[];
};

const nextFrame = () => new Promise<void>(resolve => requestAnimationFrame(() => resolve()));

function drawScale(ctx: CanvasRenderingContext2D, viewport: StackViewport, right: number, y: number) {
  const a = viewport.canvasToWorld([0, 0]);
  const b = viewport.canvasToWorld([100, 0]);
  const mmPerPixel = Math.hypot(...a.map((v, i) => v - b[i])) / 100;
  if (!Number.isFinite(mmPerPixel) || mmPerPixel <= 0) return;
  const limit = mmPerPixel * Math.min(120, right * 0.22);
  const base = 10 ** Math.floor(Math.log10(limit));
  const mm = base * (limit >= base * 5 ? 5 : limit >= base * 2 ? 2 : 1);
  const length = mm / mmPerPixel;
  ctx.fillRect(right - length, y, length, 2);
  for (const x of [right - length, right]) ctx.fillRect(x - 1, y - 4, 2, 10);
  ctx.fillText(Number(mm.toPrecision(2)) + ' mm', right - length / 2, y - 14);
}

/** Render only the live stack and Cornerstone marks. Do not copy any surrounding CARE UI. */
export async function captureKeyImage(viewport: StackViewport, selected: Series, index: number) {
  const { canvas, element } = viewport;
  const imageId = selected.ids[index];
  const source = selected.instances[index];
  const checkFrame = () => {
    if (!imageId || !source || !element.isConnected || !element.contains(canvas) ||
        element.hasAttribute('aria-busy') || getComputedStyle(element).visibility !== 'visible' ||
        tools.state.isInteractingWithTool || viewport.getCurrentImageId() !== imageId ||
        viewport.getCornerstoneImage()?.imageId !== imageId || viewport.getCurrentImageIdIndex() !== index) {
      throw new Error('Wait for the image and measurements to finish loading, then try again.');
    }
  };
  checkFrame();
  // Cornerstone schedules the pixel and annotation passes on separate animation frames.
  viewport.render();
  await nextFrame();
  checkFrame();
  tools.utilities.triggerAnnotationRender(element);
  await nextFrame();
  checkFrame();

  const layer = element.querySelector<SVGSVGElement>('div.viewport-element > svg.svg-layer');
  const { width, height } = canvas.getBoundingClientRect();
  const bounds = layer?.getBoundingClientRect();
  const voi = readWindow(viewport);
  if (!layer || layer.id !== 'svg-layer-' + viewport.id || !bounds || !width || !height ||
      !canvas.width || !canvas.height || !voi || Math.abs(bounds.width - width) > 1 ||
      Math.abs(bounds.height - height) > 1 || layer.querySelector('image, use, foreignObject, script, style')) {
    throw new Error('The image and annotation layers are not ready.');
  }
  const annotations = tools.annotation.state.getAllAnnotations()
    .filter(item => item.metadata?.referencedImageId === imageId && item.isVisible !== false);
  const labels = Array.from(layer.querySelectorAll('g[data-annotation-uid]'));
  if (annotations.length !== labels.length || annotations.some(item =>
    (item.metadata?.toolName !== tools.ArrowAnnotateTool.toolName && item.invalidated) ||
    !labels.some(label => label.getAttribute('data-annotation-uid') === item.annotationUID && label.textContent?.trim()))) {
    throw new Error('Wait for the measurement labels to update, then try again.');
  }

  const presentation = readPresentation(viewport, annotations);
  const out = document.createElement('canvas');
  const scale = canvas.width / width;
  const margin = Math.round(22 * scale);
  out.width = canvas.width + 2 * margin;
  out.height = canvas.height + 2 * margin + Math.round(44 * scale);
  const ctx = out.getContext('2d');
  if (!ctx) throw new Error('Image capture is unavailable.');
  ctx.fillStyle = '#000';
  ctx.fillRect(0, 0, out.width, out.height);
  ctx.drawImage(canvas, margin, margin);
  const series = Number.isFinite(selected.number) ? selected.number : 'unknown';
  const invert = presentation.invert !== (source['00280004']?.Value?.[0] === 'MONOCHROME1');
  ctx.save();
  ctx.scale(scale, scale);
  ctx.fillStyle = '#f1f5f9';
  ctx.font = 'bold 14px sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const labelsOnImage = stackDirections(viewport, source);
  if (Object.keys(labelsOnImage).length === 4) {
    const { top, right, bottom, left } = labelsOnImage;
    ctx.fillText(top, 22 + width / 2, 11);
    ctx.fillText(bottom, 22 + width / 2, height + 33);
    ctx.fillText(left, 11, 22 + height / 2, 20);
    ctx.fillText(right, width + 33, 22 + height / 2, 20);
  }
  ctx.font = '14px sans-serif';
  if (spacingInfo(source).calibrated) {
    drawScale(ctx, viewport, width + 22, height + 74);
  }
  ctx.textAlign = 'left';
  const projection = source['00185101']?.Value?.[0];
  const details = selected.modality + (projection ? ' ' + projection : '') + ' · Series ' + series + ' · Image ' + (index + 1) + '/' + selected.ids.length +
    ' · W ' + voi.width + ' / L ' + voi.level + (invert ? ' · Inverted' : '');
  ctx.fillText(details, 18, height + 66, width * 0.72);
  ctx.restore();

  // Keep SVG coordinates in CSS pixels while rasterizing at the backing canvas resolution.
  const svg = layer.cloneNode(true) as SVGSVGElement;
  svg.removeAttribute('style');
  svg.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
  svg.setAttribute('width', String(canvas.width));
  svg.setAttribute('height', String(canvas.height));
  svg.setAttribute('preserveAspectRatio', 'none');
  const xml = new XMLSerializer().serializeToString(svg);
  const url = URL.createObjectURL(new Blob([xml], { type: 'image/svg+xml' }));
  try {
    const overlay = new Image();
    overlay.src = url;
    await overlay.decode();
    ctx.drawImage(overlay, margin, margin);
  } finally {
    URL.revokeObjectURL(url);
  }
  const png = await new Promise<Blob | null>(resolve => out.toBlob(resolve, 'image/png'));
  checkFrame();
  if (!png) throw new Error('The key image could not be encoded.');
  const image = new File([png], selected.modality + '-series-' + series + '-image-' + (index + 1) + '.png', { type: 'image/png' });
  return { image, presentation };
}
