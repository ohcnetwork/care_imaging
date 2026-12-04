import React, { useEffect, useRef, useState } from 'react';
import * as cornerstone from '@cornerstonejs/core';
import * as tools from '@cornerstonejs/tools';
import { init as initDicomLoader, wadors } from '@cornerstonejs/dicom-image-loader';
import './style.css';
import MPR from './MPR';

const id = '@care-imaging/ohif-extension';
const uidPattern = /^[0-9]+(?:\.[0-9]+)*$/;
const CT = '1.2.840.10008.5.1.4.1.1.2';
let initialization;
const metadataRequests = new Map();
const tag = (dataset, key, fallback = '') => dataset[key]?.Value?.[0] ?? fallback;

function context() {
  const config = window.config;
  const session = config?.careImaging;
  if (!session?.sessionId || !uidPattern.test(session.studyInstanceUID || '')) {
    throw new Error('An authorized CARE study session is required. Return to the study and reopen it.');
  }
  // Archive destinations are never read from query parameters or metadata.
  const root = `/api/care_imaging/viewer/${encodeURIComponent(session.sessionId)}/dicomweb`;
  return { ...session, root };
}

async function dicomJSON(url, signal) {
  const response = await fetch(url, {
    credentials: 'same-origin', headers: { Accept: 'application/dicom+json' },
    signal, cache: 'no-store', redirect: 'error',
  });
  if (!response.ok) {
    throw new Error(response.status === 401 || response.status === 403
      ? 'This viewing session has expired or access was denied. Reopen the study in CARE.'
      : `The archive could not supply this study (${response.status}). Try reopening the study.`);
  }
  return response.json();
}

function metadata() {
  const session = context();
  if (!metadataRequests.has(session.sessionId)) {
    const promise = dicomJSON(`${session.root}/studies/${session.studyInstanceUID}/metadata`);
    metadataRequests.set(session.sessionId, promise);
    promise.catch(() => metadataRequests.delete(session.sessionId));
  }
  return metadataRequests.get(session.sessionId);
}

function initialize() {
  if (!initialization) initialization = (async () => {
    await cornerstone.init();
    await initDicomLoader({ maxWebWorkers: 2 });
    await tools.init();
    [tools.WindowLevelTool, tools.PanTool, tools.ZoomTool, tools.StackScrollTool, tools.LengthTool]
      .forEach(tool => tools.addTool(tool));
    cornerstone.cache.setMaxCacheSize(256 * 1024 * 1024);
  })();
  return initialization;
}

function imageId(dataset) {
  const session = context();
  const study = String(tag(dataset, '0020000D'));
  const series = String(tag(dataset, '0020000E'));
  const instance = String(tag(dataset, '00080018'));
  if (study !== session.studyInstanceUID || !uidPattern.test(series) || !uidPattern.test(instance)) {
    throw new Error('The archive returned invalid or out-of-scope image identifiers.');
  }
  return `wadors:${location.origin}${session.root}/studies/${study}/series/${series}/instances/${instance}/frames/1`;
}

function buildSeries(datasets) {
  const groups = new Map();
  for (const dataset of datasets) {
    const seriesUID = String(tag(dataset, '0020000E'));
    imageId(dataset); // Validate every relationship before constructing selectable series.
    if (!groups.has(seriesUID)) groups.set(seriesUID, {
      uid: seriesUID, description: String(tag(dataset, '0008103E', 'Unnamed series')),
      number: Number(tag(dataset, '00200011', 0)), modality: String(tag(dataset, '00080060', '')),
      instances: [],
    });
    groups.get(seriesUID).instances.push(dataset);
  }
  return [...groups.values()].sort((a, b) => a.number - b.number).map(series => {
    series.instances.sort((a, b) => Number(tag(a, '00200013', 0)) - Number(tag(b, '00200013', 0)));
    series.supported = series.instances.every(instance =>
      tag(instance, '00080016') === CT && Number(tag(instance, '00280008', 1)) === 1
      && String(tag(instance, '00280004')) === 'MONOCHROME2');
    return series;
  });
}

function StudyWorkstation() {
  const element = useRef(null);
  const runtime = useRef(null);
  const [series, setSeries] = useState([]);
  const [selected, setSelected] = useState(null);
  const [activeTool, setActiveTool] = useState('WindowLevel');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState('Opening authorized study…');
  const [position, setPosition] = useState(1);
  const [measurements, setMeasurements] = useState([]);
  const [windowing, setWindowing] = useState('');
  const [showHelp, setShowHelp] = useState(false);
  const [expired, setExpired] = useState(false);
  const [mpr, setMPR] = useState(false);
  const [mprReset, setMPRReset] = useState(0);

  useEffect(() => {
    const expiresAt = Date.parse(window.config?.careImaging?.expiresAt || '');
    if (!Number.isFinite(expiresAt)) return;
    const timer = setTimeout(() => {
      runtime.current?.observer?.disconnect();
      runtime.current?.engine.destroy();
      element.current?.querySelectorAll('canvas').forEach(canvas => canvas.remove());
      runtime.current = null;
      cornerstone.cache.purgeCache();
      tools.annotation.state.removeAllAnnotations();
      wadors.metaDataManager.purge();
      metadataRequests.clear();
      setMPR(false); setExpired(true); setLoading('');
      setError('This viewing session has expired. Close this window and reopen the study in CARE.');
    }, Math.max(0, expiresAt - Date.now()));
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    let alive = true;
    let observer;
    const unique = crypto.randomUUID();
    const engineId = `care-engine-${unique}`;
    const viewportId = `care-stack-${unique}`;
    const groupId = `care-tools-${unique}`;
    let engine;
    let group;
    const onImage = () => {
      if (alive && runtime.current) {
        setPosition(runtime.current.viewport.getCurrentImageIdIndex() + 1);
        const range = runtime.current.viewport.getProperties().voiRange;
        if (range) setWindowing(`W ${Math.round(range.upper - range.lower)} · L ${Math.round((range.upper + range.lower) / 2)}`);
      }
    };
    const onMeasurement = () => {
      if (!alive) return;
      const list = tools.annotation.state.getAnnotations(tools.LengthTool.toolName, element.current) || [];
      setMeasurements(list.filter(item => !item.invalidated).map(item => {
        const cached = Object.values(item.data.cachedStats || {})[0];
        return { id: item.annotationUID, value: cached?.length, unit: cached?.unit || 'mm' };
      }));
    };
    (async () => {
      try {
        await initialize();
        if (!alive) return;
        engine = new cornerstone.RenderingEngine(engineId);
        tools.annotation.state.removeAllAnnotations();
        engine.enableElement({ viewportId, type: cornerstone.Enums.ViewportType.STACK,
          element: element.current, defaultOptions: { background: [0, 0, 0] } });
        const viewport = engine.getViewport(viewportId);
        group = tools.ToolGroupManager.createToolGroup(groupId);
        [tools.WindowLevelTool, tools.PanTool, tools.ZoomTool, tools.StackScrollTool, tools.LengthTool]
          .forEach(tool => group.addTool(tool.toolName));
        group.addViewport(viewportId, engineId);
        group.setToolActive(tools.WindowLevelTool.toolName, { bindings: [{ mouseButton: tools.Enums.MouseBindings.Primary }] });
        group.setToolActive(tools.PanTool.toolName, { bindings: [{ mouseButton: tools.Enums.MouseBindings.Auxiliary }] });
        group.setToolActive(tools.ZoomTool.toolName, { bindings: [{ mouseButton: tools.Enums.MouseBindings.Secondary }] });
        group.setToolActive(tools.StackScrollTool.toolName, { bindings: [{ mouseButton: tools.Enums.MouseBindings.Wheel }] });
        runtime.current = { viewport, group, engine, viewportId };
        element.current.addEventListener(cornerstone.Enums.Events.STACK_NEW_IMAGE, onImage);
        element.current.addEventListener(cornerstone.Enums.Events.VOI_MODIFIED, onImage);
        cornerstone.eventTarget.addEventListener(tools.Enums.Events.ANNOTATION_COMPLETED, onMeasurement);
        cornerstone.eventTarget.addEventListener(tools.Enums.Events.ANNOTATION_MODIFIED, onMeasurement);
        observer = new ResizeObserver(() => engine?.resize(true, true));
        observer.observe(element.current);
        runtime.current.observer = observer;
        const rows = await metadata();
        if (!alive) return;
        const found = buildSeries(rows);
        setSeries(found);
        if (!found.length) throw new Error('No image series are available in this study.');
        setSelected(found.find(item => item.supported) || found[0]);
      } catch (failure) {
        if (alive) { setError(failure.message); setLoading(''); }
      }
    })();
    return () => {
      alive = false;
      observer?.disconnect();
      cornerstone.eventTarget.removeEventListener(tools.Enums.Events.ANNOTATION_COMPLETED, onMeasurement);
      cornerstone.eventTarget.removeEventListener(tools.Enums.Events.ANNOTATION_MODIFIED, onMeasurement);
      if (element.current) {
        element.current.removeEventListener(cornerstone.Enums.Events.STACK_NEW_IMAGE, onImage);
        element.current.removeEventListener(cornerstone.Enums.Events.VOI_MODIFIED, onImage);
      }
      runtime.current = null;
      tools.ToolGroupManager.destroyToolGroup(groupId);
      engine?.destroy();
      tools.annotation.state.removeAllAnnotations();
      wadors.metaDataManager.purge();
      cornerstone.cache.purgeCache();
      metadataRequests.clear();
    };
  }, []);

  useEffect(() => {
    if (!selected || !runtime.current) return;
    let alive = true;
    setError(''); setMeasurements([]); setPosition(1);
    setMPR(false);
    if (!selected.supported) {
      setLoading('');
      setError('Unsupported series. This local profile validates single-frame MONOCHROME2 CT only. Return to CARE to review other data.');
      return;
    }
    setLoading('Loading image pixels…');
    tools.annotation.state.removeAllAnnotations();
    (async () => {
      try {
        const ids = selected.instances.map(instance => {
          const image = imageId(instance);
          wadors.metaDataManager.add(image, instance);
          return image;
        });
        await runtime.current.viewport.setStack(ids);
        if (!alive) return;
        runtime.current.viewport.render();
        setLoading('');
      } catch (failure) {
        if (alive) { setError(failure.message || 'Image retrieval failed.'); setLoading(''); }
      }
    })();
    return () => { alive = false; };
  }, [selected]);

  function selectTool(name) {
    const group = runtime.current?.group;
    if (!group) return;
    ['WindowLevel', 'Pan', 'Zoom', 'Length'].forEach(tool => group.setToolPassive(tool));
    group.setToolActive('Pan', { bindings: [
      { mouseButton: tools.Enums.MouseBindings.Auxiliary },
      ...(name === 'Pan' ? [{ mouseButton: tools.Enums.MouseBindings.Primary }] : []),
    ] });
    group.setToolActive('Zoom', { bindings: [
      { mouseButton: tools.Enums.MouseBindings.Secondary },
      ...(name === 'Zoom' ? [{ mouseButton: tools.Enums.MouseBindings.Primary }] : []),
    ] });
    if (name !== 'Pan' && name !== 'Zoom') group.setToolActive(name, { bindings: [{ mouseButton: tools.Enums.MouseBindings.Primary }] });
    setActiveTool(name);
  }
  function scroll(delta) {
    if (mpr) return;
    const viewport = runtime.current?.viewport;
    if (!viewport || !selected?.supported) return;
    const index = Math.max(0, Math.min(selected.instances.length - 1, viewport.getCurrentImageIdIndex() + delta));
    viewport.setImageIdIndex(index).then(() => viewport.render()).catch(() => setError('Could not load the selected image.'));
  }
  function clearMeasurements() {
    if (!element.current) return;
    const list = tools.annotation.state.getAnnotations(tools.LengthTool.toolName, element.current) || [];
    list.forEach(item => tools.annotation.state.removeAnnotation(item.annotationUID));
    runtime.current?.viewport.render(); setMeasurements([]);
  }
  return <main className="care-ohif" data-testid="care-ohif-workstation" tabIndex={0}
    onKeyDown={event => {
      if (event.key === 'ArrowDown' || event.key === 'ArrowRight') { event.preventDefault(); scroll(1); }
      if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') { event.preventDefault(); scroll(-1); }
      const tool = {w: 'WindowLevel', p: 'Pan', z: 'Zoom', l: 'Length'}[event.key.toLowerCase()];
      if (tool && !(mpr && tool === 'Length')) selectTool(tool);
    }}>
    <header className="care-viewer-header">
      <div><strong>CARE <span>IMAGING</span></strong><small>OHIF study workstation</small></div>
      <span className="care-validation">Local validation profile · Synthetic imaging</span>
      <button onClick={() => window.close()}>Close viewer</button>
    </header>
    <section className="care-viewer-tools" aria-label="Image tools">
      {['WindowLevel', 'Pan', 'Zoom', 'Length'].map(name => <button key={name}
        disabled={expired || (mpr && name === 'Length')}
        aria-pressed={activeTool === name} onClick={() => selectTool(name)}>
        {{ WindowLevel: 'Window / level', Pan: 'Pan', Zoom: 'Zoom', Length: 'Measure length' }[name]}</button>)}
      <button disabled={expired || !selected?.supported || selected.instances.length < 3} aria-pressed={mpr}
        onClick={() => { clearMeasurements(); selectTool('WindowLevel'); setMPR(!mpr); }}>MPR</button>
      <button disabled={expired} onClick={() => {
        if (mpr) setMPRReset(current => current + 1);
        else { runtime.current?.viewport.resetCamera(); runtime.current?.viewport.resetProperties(); runtime.current?.viewport.render(); }
      }}>Reset view</button>
      <button onClick={() => setShowHelp(!showHelp)} aria-expanded={showHelp}>Controls</button>
      <span>{windowing}</span>
    </section>
    {showHelp && <aside className="care-viewer-help">Drag with the left mouse button to use the selected tool. Right drag zooms; middle drag pans; the wheel moves through slices. Measurements are temporary and are not saved to the clinical record. MPR requires complete, uniform CT geometry; MPR measurements, compressed, multiframe, and non-CT profiles are not yet validated.</aside>}
    <div className="care-viewer-body">
      <aside className="care-series" aria-label="Study series">
        <h2>Series <span>{series.length}</span></h2>
        {series.map(item => <button key={item.uid} onClick={() => setSelected(item)}
          aria-pressed={selected?.uid === item.uid}>
          <span className="care-series-icon">{item.modality || '—'}</span>
          <strong>{item.description}</strong><small>{item.instances.length} images · Series {item.number}</small>
          {!item.supported && <em>Unsupported profile</em>}
        </button>)}
        <p>Series are scoped to this authorized study session.</p>
      </aside>
      <section className="care-image-region" aria-label="DICOM image">
        <div ref={element} className="care-image" data-testid="dicom-viewport"
          style={{visibility: expired || mpr || (selected && !selected.supported) ? 'hidden' : 'visible'}}
          onContextMenu={event => event.preventDefault()} />
        {!mpr && <div className="care-image-overlay">{selected?.description}<br/>{position} / {selected?.instances.length || 0}</div>}
        {mpr && !expired && <MPR series={selected} getImageId={imageId} activeTool={activeTool} resetVersion={mprReset} />}
        {loading && <div className="care-viewer-status" role="status">{loading}</div>}
        {error && <div className="care-viewer-status care-viewer-error" role="alert">{error}</div>}
        {!mpr && <nav className="care-slice-controls" aria-label="Slice navigation">
          <button aria-label="Previous image" onClick={() => scroll(-1)}>←</button>
          <span>Image {position} of {selected?.instances.length || 0}</span>
          <button aria-label="Next image" onClick={() => scroll(1)}>→</button>
        </nav>}
      </section>
      <aside className="care-measurements" aria-label="Measurements">
        <h2>Measurements</h2><p>Temporary, unsaved annotations</p>
        {measurements.length ? measurements.map((item, i) => <div key={item.id} className="care-measurement">Length {i + 1}<strong>{Number(item.value).toFixed(1)} {item.unit}</strong></div>) : <p>Select Measure length, then place two points on the image.</p>}
        <button onClick={clearMeasurements} disabled={!measurements.length}>Clear measurements</button>
        <hr/><p>Clinical reporting and authorization remain in CARE. Reopen the study if the session expires.</p>
      </aside>
    </div>
  </main>;
}

export default {
  id,
  preRegistration: async ({ servicesManager }) => {
    await initialize();
    // Bind the documented OHIF prefetch event/cache interface to real
    // Cornerstone facilities. Prefetch remains disabled for this bounded stack.
    const prefetch = servicesManager.services.studyPrefetcherService;
    prefetch.requestType = cornerstone.Enums.RequestType.Prefetch;
    prefetch.imageLoadPoolManager = cornerstone.imageLoadPoolManager;
    prefetch.imageLoader = cornerstone.imageLoader;
    prefetch.cache = { isImageCached: image => !!cornerstone.cache.getImageLoadObject(image) };
    prefetch.imageLoadEventsManager = {
      addEventListeners: (loaded, failed) => [
        [cornerstone.Enums.Events.IMAGE_LOADED, loaded],
        [cornerstone.Enums.Events.IMAGE_LOAD_FAILED, failed],
      ].map(([event, callback]) => {
        cornerstone.eventTarget.addEventListener(event, callback);
        return { unsubscribe: () => cornerstone.eventTarget.removeEventListener(event, callback) };
      }),
    };
  },
  getLayoutTemplateModule: () => [{ name: 'care', component: StudyWorkstation }],
  getDataSourcesModule: () => [{
    name: 'scopedDicomweb', type: 'webApi',
    createDataSource: () => ({
      initialize: async () => { context(); },
      getStudyInstanceUIDs: () => [context().studyInstanceUID],
      query: { studies: { search: async () => {
        const session = context();
        return dicomJSON(`${session.root}/studies?StudyInstanceUID=${encodeURIComponent(session.studyInstanceUID)}`);
      } } },
      // This mode owns its Cornerstone layout and in-memory image metadata.
      // Fetch real metadata into that cache; no OHIF display-set jobs are used.
      retrieve: { series: { metadata: async () => { await metadata(); return []; } } },
    }),
  }],
};
