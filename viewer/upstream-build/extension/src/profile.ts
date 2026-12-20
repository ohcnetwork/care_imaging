/** Native single-frame grayscale SOP classes validated by the archive. */
const SOP = {
  CT: '1.2.840.10008.5.1.4.1.1.2',
  MR: '1.2.840.10008.5.1.4.1.1.4',
  CR: '1.2.840.10008.5.1.4.1.1.1',
  DX: '1.2.840.10008.5.1.4.1.1.1.1',
};

type Dataset = Record<string, { Value?: unknown[] | boolean }>;
const tag = (data: Dataset, key: string) => data?.[key]?.Value?.[0];

export function isProjection(modality: unknown) {
  return modality === 'DX' || modality === 'CR';
}

export function supported(instance: Dataset) {
  const modality = tag(instance, '00080060') as keyof typeof SOP;
  const bits = Number(tag(instance, '00280100'));
  const monochrome = tag(instance, '00280004');
  const projection = isProjection(modality);
  return !!SOP[modality] && SOP[modality] === tag(instance, '00080016') &&
    Number(tag(instance, '00280008') ?? 1) === 1 &&
    Number(tag(instance, '00280002')) === 1 &&
    (bits === 16 || (projection && bits === 8)) &&
    (monochrome === 'MONOCHROME2' || (projection && monochrome === 'MONOCHROME1'));
}

function pair(data: Dataset, key: string) {
  const raw = data?.[key]?.Value;
  const values = Array.isArray(raw) ? raw.map(Number) : null;
  return values?.length === 2 && values.every(v => v > 0 && Number.isFinite(v)) ? values : null;
}

// DICOM PS3.3 §10.7.1.1. Detector spacing alone is not patient calibration.
// Preserve display aspect even when the only reliable measurement unit is px.
export function spacingInfo(data: Dataset) {
  const pixels = pair(data, '00280030');
  const detector = pair(data, '00181164');
  const type = tag(data, '00280A02');
  const projection = isProjection(tag(data, '00080060'));
  const calibrated = !!pixels && (!projection || type === 'GEOMETRY' || type === 'FIDUCIAL'
    || (!!detector && detector.some((v, i) => v !== pixels[i])));
  const [row, column] = pixels ?? detector ?? pair(data, '00280034') ?? [1, 1];
  return { calibrated, pixels, ratio: row / column };
}

// Do not reuse a stack's intensity lookup table or spacing for differently
// calibrated projections. A single acquisition can contain several views.
export function stackKey(data: Dataset) {
  const uid = tag(data, '0020000E');
  if (!isProjection(tag(data, '00080060'))) return uid;
  const { calibrated, pixels, ratio } = spacingInfo(data);
  return JSON.stringify([uid, tag(data, '00080060'), tag(data, '00280004'), calibrated, pixels, ratio]);
}
