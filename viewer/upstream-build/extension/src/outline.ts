import type { StackViewport } from '@cornerstonejs/core';

type Point = [number, number];
export type Outline = { imageId: string; points: Point[] };

export function validOutline(points: unknown): points is Point[] {
  if (!Array.isArray(points) || points.length < 3 || points.length > 256 ||
      !points.every(p => Array.isArray(p) && p.length === 2 &&
        p.every(n => Number.isInteger(n) && n >= 0 && n <= 1000))) return false;
  const keys = new Set(points.map(([x, y]) => x * 1001 + y));
  if (keys.size !== points.length) return false;
  return points.reduce((area, [x, y], i) => {
    const [u, v] = points[(i + 1) % points.length];
    return area + x * v - y * u;
  }, 0) !== 0;
}

// The model suggests one axial outline. Never extrapolate to a different
// plane, including during the transition between requested and loaded pixels.
export function projectOutline(viewport: StackViewport, outline?: Outline) {
  if (!outline || viewport.getCurrentImageId() !== outline.imageId ||
      viewport.getCornerstoneImage()?.imageId !== outline.imageId) return;
  const { imageData, dimensions: [cols, rows] } = viewport.getImageData();
  // The planar transform is affine. Project the basis once per render.
  const project = (x: number, y: number) => viewport.worldToCanvas(
    imageData.indexToWorld([x, y, 0])
  );
  const [x, y] = project(0, 0);
  const [a, b] = project(cols - 1, 0);
  const [c, d] = project(0, rows - 1);
  if (![x, y, a, b, c, d].every(Number.isFinite)) return;
  return outline.points.map(([u, v]) => [
    x + (u * (a - x) + v * (c - x)) / 1000,
    y + (u * (b - y) + v * (d - y)) / 1000,
  ] as Point);
}
