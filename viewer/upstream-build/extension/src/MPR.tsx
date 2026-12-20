import React, { useEffect, useRef, useState } from 'react';
import * as core from '@cornerstonejs/core';
import * as tools from '@cornerstonejs/tools';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Orientation } from './Controls';
import { bindTools, directions, navigation, readWindow, writeWindow } from './imaging';

const value = (item, key) => item[key]?.Value;
const vector = (item, key, length) => {
  const result = value(item, key)?.map(Number);
  if (result?.length !== length || result.some(number => !Number.isFinite(number))) {
    throw new Error('MPR requires complete image geometry. This series can be reviewed in stack mode.');
  }
  return result;
};
const near = (a, b) => Math.abs(a - b) < 0.001;
const dot = (a, b) => a.reduce((sum, x, i) => sum + x * b[i], 0);

export function validatedGeometry(instances) {
  if (instances.length < 3 || instances.length > 512) throw new Error('This MPR profile requires 3–512 uniformly spaced images.');
  const first = instances[0];
  const orientation = vector(first, '00200037', 6);
  const row = orientation.slice(0, 3), column = orientation.slice(3);
  const normal = [row[1] * column[2] - row[2] * column[1], row[2] * column[0] - row[0] * column[2], row[0] * column[1] - row[1] * column[0]];
  if (!near(dot(row, row), 1) || !near(dot(column, column), 1) || !near(dot(row, column), 0)) {
    throw new Error('MPR requires orthogonal image orientation. Use stack mode for this series.');
  }
  const spacing = vector(first, '00280030', 2);
  const rows = Number(value(first, '00280010')?.[0]), columns = Number(value(first, '00280011')?.[0]);
  const frameOfReference = value(first, '00200052')?.[0];
  if (!frameOfReference || rows < 1 || columns < 1 || rows > 1024 || columns > 1024 || spacing.some(number => number <= 0)
    || rows * columns * instances.length * 4 > 128 * 1024 * 1024) {
    throw new Error('The series exceeds the validated MPR geometry or memory limits. Use stack mode.');
  }
  const ordered = instances.map(item => {
    if (value(item, '00200052')?.[0] !== frameOfReference
      || Number(value(item, '00280010')?.[0]) !== rows || Number(value(item, '00280011')?.[0]) !== columns
      || vector(item, '00200037', 6).some((x, i) => !near(x, orientation[i]))
      || vector(item, '00280030', 2).some((x, i) => !near(x, spacing[i]))) {
      throw new Error('Inconsistent image geometry prevents MPR. Use stack mode.');
    }
    const position = vector(item, '00200032', 3);
    return { item, position, distance: dot(position, normal) };
  }).sort((a, b) => a.distance - b.distance);
  const sliceSpacing = ordered[1].distance - ordered[0].distance;
  if (sliceSpacing <= 0) throw new Error('Duplicate image positions prevent MPR. Use stack mode.');
  for (let i = 1; i < ordered.length; i++) {
    const offset = ordered[i].position.map((x, axis) => x - ordered[0].position[axis]);
    if (!near(ordered[i].distance - ordered[i - 1].distance, sliceSpacing)
      || !near(dot(offset, row), 0) || !near(dot(offset, column), 0)) {
      throw new Error('Nonuniform spacing or gantry tilt is outside this MPR profile. Use stack mode.');
    }
  }
  return { instances: ordered.map(item => item.item), dimensions: [columns, rows, instances.length],
    spacing: [spacing[1], spacing[0], sliceSpacing] };
}

const planes = [
  ['Axial', core.Enums.OrientationAxis.AXIAL],
  ['Coronal', core.Enums.OrientationAxis.CORONAL],
  ['Sagittal', core.Enums.OrientationAxis.SAGITTAL],
];

export default function MPR({ series, initialIndex, getImageId, activeTool, resetVersion, view, setWindow, overlays }) {
  const elements = useRef([]);
  const runtime = useRef(null);
  const [points, setPoints] = useState([]);
  const [labels, setLabels] = useState([]);
  const [positions, setPositions] = useState([]);
  const [status, setStatus] = useState('Loading volume…');
  const [error, setError] = useState('');
  const [geometry, setGeometry] = useState(null);
  const [samples, setSamples] = useState(null);
  useEffect(() => {
    const events = new AbortController();
    let repaint = 0;
    let alive = true, engine, group, volume, observer, timer;
    const unique = crypto.randomUUID();
    const engineId = `care-mpr-${unique}`, groupId = `care-mpr-tools-${unique}`;
    const volumeId = `cornerstoneStreamingImageVolume:care-${unique}`;
    const ids = planes.map(([name]) => `care-mpr-${name}-${unique}`);
    (async () => {
      try {
        const expected = validatedGeometry(series.instances);
        const imageIds = expected.instances.map(getImageId);
        core.imageLoadPoolManager.setMaxSimultaneousRequests(core.Enums.RequestType.Prefetch, 2);
        volume = await core.volumeLoader.createAndCacheVolume(volumeId, { imageIds });
        if (!alive) {
          volume.cancelLoading();
          if (core.cache.getVolume(volumeId)) core.cache.removeVolumeLoadObject(volumeId);
          return;
        }
        await new Promise((resolve, reject) => {
          timer = setTimeout(() => { volume.cancelLoading(); reject(new Error('The volume did not finish loading. Return to stack mode and retry.')); }, 60000);
          volume.load(result => {
            clearTimeout(timer);
            if (!result.success || result.framesLoaded !== imageIds.length) reject(new Error('Not all images could be loaded. MPR is unavailable.'));
            else resolve(null);
          });
        });
        if (!alive) return;
        if (volume.dimensions.some((x, i) => x !== expected.dimensions[i])
          || volume.spacing.some((x, i) => !near(x, expected.spacing[i]))) throw new Error('The reconstructed volume does not match the acquired geometry.');
        engine = new core.RenderingEngine(engineId);
        engine.setViewports(planes.map(([, orientation], i) => ({ viewportId: ids[i],
          type: core.Enums.ViewportType.ORTHOGRAPHIC, element: elements.current[i],
          defaultOptions: { orientation, background: [0, 0, 0] } })));
        group = tools.ToolGroupManager.createToolGroup(groupId);
        navigation.forEach(tool => group.addTool(tool.toolName));
        ids.forEach(viewport => group.addViewport(viewport, engineId));
        await core.setVolumesForViewports(engine, [{ volumeId }], ids);
        if (!alive) return;
        const state = { engine, group, ids, volumeId, syncing: false };
        runtime.current = state;
        const views = ids.map(id => engine.getViewport(id));
        setLabels(views.map(directions));
        // Start at the center of the actual source slice, even for oblique acquisitions.
        const source = series.instances[initialIndex];
        const origin = vector(source, '00200032', 3);
        const orientation = vector(source, '00200037', 6);
        const centerWorld = origin.map((v, i) => v
          + orientation[i] * expected.spacing[0] * (expected.dimensions[0] - 1) / 2
          + orientation[i+3] * expected.spacing[1] * (expected.dimensions[1] - 1) / 2);
        views.forEach(plane => plane.jumpToWorld(centerWorld));
        // The fixed axial, coronal and sagittal planes form an orthonormal basis.
        // Project their intersection into screen coordinates after any pan, zoom or scroll.
        const project = () => {
          if (repaint) return;
          repaint = requestAnimationFrame(() => {
            repaint = 0;
            if (!alive) return;
            const world = [0, 0, 0];
            for (const plane of views) {
              const { focalPoint, viewPlaneNormal: n } = plane.getCamera();
              const distance = dot(focalPoint, n);
              world.forEach((_, i) => { world[i] += distance * n[i]; });
            }
            setPoints(views.map(plane => plane.worldToCanvas(world)));
          });
        };
        project();
        const position = () => setPositions(ids.map(id => {
          const plane = engine.getViewport(id);
          return (plane.getSliceIndex() + 1) + ' / ' + plane.getNumberOfSlices();
        }));
        for (const id of ids) {
          const plane = engine.getViewport(id);
          writeWindow(plane, view, view.invert);
          plane.element.addEventListener(core.Enums.Events.VOI_MODIFIED, () => {
            if (state.syncing || !alive) return;
            const values = readWindow(plane);
            if (values) setWindow(values, !!plane.getProperties().invert);
          }, { signal: events.signal });
          plane.element.addEventListener(core.Enums.Events.CAMERA_MODIFIED, project, { signal: events.signal });
          plane.element.addEventListener(core.Enums.Events.VOLUME_NEW_IMAGE, position, { signal: events.signal });
        }
        position();
        observer = new ResizeObserver(() => { engine.resize(true, true); project(); });
        elements.current.forEach(element => observer.observe(element));
        // Geometry and voxel probes are in-memory validation observability only;
        // they are never sent to a metrics service, log, or clinical record.
        const center = expected.dimensions.map(x => Math.floor(x / 2));
        const probePoints = [[0, 0, 0], [center[0], center[1], 0], center,
          [center[0], center[1], expected.dimensions[2] - 1]];
        setSamples(probePoints.map(ijk => ({ ijk, value: volume.voxelManager.getAtIJK(...ijk) })));
        setGeometry({ dimensions: volume.dimensions, spacing: volume.spacing,
          origin: volume.origin, direction: volume.direction });
        setStatus('');
      } catch (failure) { if (alive) { setError(failure.message); setStatus(''); } }
    })();
    return () => {
      alive = false; events.abort(); cancelAnimationFrame(repaint); clearTimeout(timer); observer?.disconnect(); volume?.cancelLoading();
      runtime.current = null;
      tools.ToolGroupManager.destroyToolGroup(groupId); engine?.destroy();
      if (core.cache.getVolume(volumeId)) core.cache.removeVolumeLoadObject(volumeId);
      elements.current.forEach(element => element?.querySelectorAll('canvas').forEach(canvas => canvas.remove()));
    };
  }, [series]);

  useEffect(() => {
    if (runtime.current) bindTools(runtime.current.group, navigation, activeTool);
  }, [activeTool, status]);

  useEffect(() => {
    const state = runtime.current;
    if (!state) return;
    state.syncing = true;
    try {
      for (const id of state.ids) writeWindow(state.engine.getViewport(id), view, view.invert);
    } finally {
      state.syncing = false;
    }
  }, [view.width, view.level, view.invert, status]);

  useEffect(() => {
    const state = runtime.current;
    if (state) state.ids.forEach(viewport => { state.engine.getViewport(viewport).resetCamera(); state.engine.getViewport(viewport).render(); });
  }, [resetVersion]);

  function locate(event, i) {
    const state = runtime.current;
    if (activeTool !== 'Locate' || !state || event.button !== 0) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const plane = state.engine.getViewport(state.ids[i]);
    const point = plane.canvasToWorld([event.clientX - bounds.left, event.clientY - bounds.top]);
    const data = plane.getImageData().imageData;
    const ijk = data.worldToIndex(point);
    if (ijk.some((v, j) => v < -0.5 || v > data.getDimensions()[j] - 0.5)) return;
    state.ids.forEach(id => state.engine.getViewport(id).jumpToWorld(point));
  }

  return <div className="care-mpr" data-testid="mpr-layout"
    data-volume-geometry={geometry ? JSON.stringify(geometry) : ''}
    data-volume-probes={samples ? JSON.stringify(samples) : ''}>
    {planes.map(([name], i) => <section className={`care-mpr-plane care-mpr-${name.toLowerCase()}`} key={name}>
      <div ref={element => { elements.current[i] = element; }} onClick={event => locate(event, i)}
        className={activeTool === 'Locate' ? 'care-mpr-image care-locating' : 'care-mpr-image'} data-testid={`mpr-${name.toLowerCase()}`} onContextMenu={event => event.preventDefault()} />
      {activeTool === 'Locate' && points[i] && <div className="care-intersection"
        style={{ left: points[i][0], top: points[i][1] }} aria-hidden="true"/>}
      <header>{name}</header>
      {overlays && labels[i] && <Orientation directions={labels[i]}/>}
      <nav aria-label={`${name} plane navigation`}>
        <button aria-label={`Previous ${name.toLowerCase()} plane`} disabled={!geometry} onClick={() => {
          const state = runtime.current; if (state) core.utilities.scroll(state.engine.getViewport(state.ids[i]), { delta: -1, volumeId: state.volumeId });
        }}><ChevronLeft/></button>
        <span>{positions[i]}</span>
        <button aria-label={`Next ${name.toLowerCase()} plane`} disabled={!geometry} onClick={() => {
          const state = runtime.current; if (state) core.utilities.scroll(state.engine.getViewport(state.ids[i]), { delta: 1, volumeId: state.volumeId });
        }}><ChevronRight/></button>
      </nav>
    </section>)}
    {geometry && <output className="care-mpr-geometry">{geometry.dimensions.join(' × ')} · {geometry.spacing.map(x => Number(x.toFixed(3))).join(' × ')} mm · W {view.width} / L {view.level}</output>}
    {(status || error) && <div className={`care-viewer-status ${error ? 'care-viewer-error' : ''}`} role={error ? 'alert' : 'status'}>{error || status}</div>}
  </div>;
}
