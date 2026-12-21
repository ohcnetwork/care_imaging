// From the integration workspace: node --test care_imaging/viewer/upstream-build/profile.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spacingInfo, stackKey, supported } from './extension/src/profile.ts';

import { validOutline, projectOutline } from './extension/src/outline.ts';

const storage = '1.2.840.10008.5.1.4.1.1.';
const item = (...Value) => ({ Value });
function dataset(modality, suffix, bits = 16, photo = 'MONOCHROME2') {
  return {
    '00080060': item(modality), '00080016': item(storage + suffix),
    '0020000E': item('1.2.3.4'), '00280100': item(bits), '00280002': item(1),
    '00280004': item(photo),
  };
}

test('recognized native grayscale SOP classes require the matching modality', () => {
  for (const [modality, suffix] of [['MR', '4'], ['CT', '2'], ['CR', '1'], ['DX', '1.1']]) {
    const data = dataset(modality, suffix);
    assert.ok(supported(data));
    assert.ok(!supported({ ...data, '00280008': item(2) }));
    assert.ok(!supported({ ...data, '00280004': item('RGB') }));
    assert.ok(!supported({ ...data, '00280002': item(3) }));
    assert.ok(!supported({ ...data, '00080060': item('PT') }));
  }
  assert.ok(supported(dataset('CR', '1', 8, 'MONOCHROME1')));
  assert.ok(!supported(dataset('MR', '4', 8)));
  assert.ok(!supported(dataset('DX', '1.1.1'))); // For-processing.
  assert.ok(!supported(dataset('CT', '4')));
});

test('unknown magnification and detector-only spacing keep projections in pixel units', () => {
  const data = { ...dataset('DX', '1.1'), '00181164': item(0.4, 0.2) };
  assert.equal(spacingInfo(data).calibrated, false);
  assert.equal(spacingInfo(data).ratio, 2);
  data['00280030'] = data['00181164'];
  assert.equal(spacingInfo(data).calibrated, false);
  delete data['00181164'];
  assert.equal(spacingInfo(data).calibrated, false);
  data['00280A02'] = item('FIDUCIAL');
  assert.equal(spacingInfo(data).calibrated, true);
  data['00280030'] = item(0, 0.25);
  assert.equal(spacingInfo(data).calibrated, false);
});

test('patient spacing and explicitly calibrated spacing preserve row and column order', () => {
  const pixels = item('0.6', '0.3');
  const info = { pixels: [0.6, 0.3], calibrated: true, ratio: 2 };
  assert.deepEqual(spacingInfo({ ...dataset('MR', '4'), '00280030': pixels }), info);
  assert.deepEqual(spacingInfo({
    ...dataset('CR', '1'), '00280030': pixels, '00181164': item('0.8', '0.4'),
  }), info);
  assert.deepEqual(spacingInfo({
    ...dataset('DX', '1.1'), '00280030': pixels, '00280A02': item('GEOMETRY'),
  }), info);
});

test('one radiograph series cannot reuse an incompatible grayscale or calibration stack', () => {
  const data = { ...dataset('CR', '1'), '00280030': item(0.4, 0.4) };
  assert.notEqual(stackKey(data), stackKey({ ...data, '00280004': item('MONOCHROME1') }));
  assert.notEqual(stackKey(data), stackKey({ ...data, '00280A02': item('FIDUCIAL') }));
  assert.notEqual(stackKey(data), stackKey({ ...data, '00280030': item(0.4, 0.6) }));
  assert.equal(stackKey(data), stackKey({ ...data, '00080018': item('1.2.3.7') }));
});


test('CareAI outlines have bounded, distinct normalized coordinates and enclose an area', () => {
  const shape = [[5, 30], [0, 1000], [999, 99]];
  assert.equal(validOutline(shape), true);
  for (const bad of [null, [1, 2], [[1,1], [2,2], [3,3]], [...shape, shape[1]],
    [...shape, [1.5, 2]], [...shape, [1001, 500]], [...shape, ['8', 3]], Array(257).fill([1,1])])
    assert.equal(validOutline(bad), false);
});

test('a saved CT outline follows zoom and rotation only on the referenced, loaded slice', () => {
  let loaded = 'before';
  let requested = 'target';
  let scale = 1;
  const viewport = {
    getCornerstoneImage: () => ({ imageId:loaded }),
    getCurrentImageId: () => requested,
    getImageData: () => ({ dimensions:[401,201], imageData:{ indexToWorld: point=>point } }),
    worldToCanvas: ([x,y]) => [100 + scale*y, 150 - scale*x],
  };
  const outline = {imageId:'target',points:[[100,0],[500,500],[0,1000]]};
  assert.equal(projectOutline(viewport,outline), undefined);
  loaded = 'target';
  assert.deepEqual(projectOutline(viewport,outline), [[100,110],[200,-50],[300,150]]);
  scale = 2;
  assert.deepEqual(projectOutline(viewport,outline), [[100,70],[300,-250],[500,150]]);
  requested = 'after';
  assert.equal(projectOutline(viewport,outline), undefined);
  loaded = 'after';
  assert.equal(projectOutline(viewport,outline), undefined);
});
