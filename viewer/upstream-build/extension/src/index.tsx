import React, { useEffect, useRef, useState } from 'react';
import * as cornerstone from '@cornerstonejs/core';
import * as tools from '@cornerstonejs/tools';
import { init as initDicomLoader, wadors } from '@cornerstonejs/dicom-image-loader';
import './style.css';
import MPR, { validatedGeometry } from './MPR';
import { bindTools, clamp, dicomWindow, initialSlice, navigation, projectionPlane, readWindow, stackDirections, tag, writeWindow } from './imaging';
import { Hints, Inspector, Overlay, Playback, Projections, SeriesPanel, Toolbar, toolList } from './Controls';
import { createMarks, MARK_TOOLS } from './marks';
import { captureKeyImage } from './keyImage';
import { isProjection, stackKey, supported } from './profile';
import { projectOutline } from './outline';
import { validPresentation } from './presentation';
import { ImagePlus } from 'lucide-react';

const stackTools = [...navigation, ...MARK_TOOLS];

const id = '@care-imaging/ohif-extension';
const uidPattern = /^[0-9]+(?:\.[0-9]+)*$/;
let initialization;
const metadataRequests = new Map();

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
    cornerstone.metaData.addProvider(projectionPlane, 10001);
    await tools.init();
    stackTools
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
    const key = stackKey(dataset);
    if (!groups.has(key)) groups.set(key, {
      key,
      uid: seriesUID, description: String(tag(dataset, '0008103E', 'Unnamed series')),
      number: Number(tag(dataset, '00200011', 0)), modality: String(tag(dataset, '00080060', '')),
      instances: [],
    });
    groups.get(key).instances.push(dataset);
  }
  return [...groups.values()].sort((a, b) => a.number - b.number).map(series => {
    series.instances.sort((a, b) => Number(tag(a, '00200013', 0)) - Number(tag(b, '00200013', 0)));
    series.supported = series.instances.every(instance =>
      tag(instance, '00080060') === series.modality && supported(instance));
    if (series.supported) {
      if (!isProjection(series.modality)) try {
        series.instances = validatedGeometry(series.instances).instances;
      } catch {
        // Nonuniform or incomplete stacks remain navigable in instance order.
      }
      series.ids = series.instances.map(instance => {
        const image = imageId(instance);
        wadors.metaDataManager.add(image, instance);
        return image;
      });
    }
    return series;
  });
}

function StudyWorkstation() {
  const element = useRef<HTMLDivElement>(null);
  const runtime = useRef(null);
  const [series, setSeries] = useState([]);
  const [selected, setSelected] = useState(null);
  const [active, setActive] = useState('WindowLevel');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState('Opening study…');
  const [index, setIndex] = useState(0);
  const [retry, setRetry] = useState(0);
  const [showOutline, setShowOutline] = useState(true);
  const [view, setView] = useState(null);
  const [marks, setMarks] = useState([]);
  const [canUndo, setCanUndo] = useState(false);
  const [expired, setExpired] = useState(false);
  const [mpr, setMPR] = useState(false);
  const [mprReset, setMPRReset] = useState(0);
  const [help, setHelp] = useState(false);
  const [overlays, setOverlays] = useState(true);
  const [compact, setCompact] = useState(window.innerWidth < 960);
  const [left, setLeft] = useState(!compact);
  const [right, setRight] = useState(window.innerWidth >= 1120);
  const [tab, setTab] = useState('display');
  const [fps, setFPS] = useState(10);
  const [playing, setPlaying] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const [captureError, setCaptureError] = useState('');
  const count = selected?.instances.length ?? 0;
  const ready = !!view && !loading && !error && !expired;
  const projection = isProjection(selected?.modality);
  const projectionViews = projection && series.length > 1 &&
    series.every(item => item.supported && item.instances.length === 1 && isProjection(item.modality));
  const canMPR = ready && count >= 3 && !projection;
  const hasOutline = ready && !mpr && !!view?.outline;
  const reportEnabled = ready && !mpr && window.parent !== window && window.name === 'care-report-images';
  const restore = useRef(null);
  const stop = () => setPlaying(false);

  async function addToReport() {
    const state = runtime.current;
    if (!ready || capturing || playing || mpr || state?.current !== selected) return;
    setCapturing(true);
    setCaptureError('');
    try {
      if (state.moving || state.target != null || tools.state.isInteractingWithTool) {
        throw new Error('Finish your measurement and wait for the image to settle.');
      }
      if (hasOutline && showOutline) {
        throw new Error('The outline is already in the report. Hide it before capturing a new view.');
      }
      const { image, presentation } = await captureKeyImage(state.viewport, selected, index);
      const session = context();
      if (state !== runtime.current || state.current !== selected ||
          Date.parse(session.expiresAt) <= Date.now()) return;
      // Only the embedding CARE order can choose a destination or initiate an upload.
      window.parent.postMessage({
        type: 'care-imaging:key-image', sessionId: session.sessionId, studyId: session.studyId,
        seriesUID: selected.uid, sopUID: tag(selected.instances[index], '00080018'),
        image, presentation, modality: selected.modality, seriesNumber: selected.number, imageNumber: index + 1,
      }, window.location.origin);
    } catch (failure) {
      setCaptureError(failure instanceof Error ? failure.message : 'Unable to capture this image.');
    } finally {
      setCapturing(false);
    }
  }
  useEffect(() => { setCaptureError(''); }, [selected, index, mpr, marks, showOutline]);

  useEffect(() => {
    const expiresAt = Date.parse(window.config?.careImaging?.expiresAt || '');
    const end = () => {
      setExpired(true);
      stop();
      setSeries([]);
      setSelected(null);
      setMarks([]);
    };
    const timer = Number.isFinite(expiresAt) ? setTimeout(end, Math.max(0, expiresAt - Date.now())) : undefined;
    const channel = typeof BroadcastChannel === 'function'
      ? new BroadcastChannel('care-imaging-end-' + window.config.careImaging.sessionId) : null;
    if (channel) channel.onmessage = event => { if (event.data === 'end') end(); };
    const query = window.matchMedia('(max-width: 959px)');
    const wide = window.matchMedia('(min-width: 1120px)');
    const resize = () => {
      setCompact(query.matches);
      setLeft(!query.matches);
      setRight(wide.matches);
    };
    query.addEventListener('change', resize);
    wide.addEventListener('change', resize);
    document.addEventListener('visibilitychange', stop);
    return () => {
      clearTimeout(timer);
      channel?.close();
      query.removeEventListener('change', resize);
      wide.removeEventListener('change', resize);
      document.removeEventListener('visibilitychange', stop);
    };
  }, []);

  useEffect(() => {
    if (expired) return;
    const node = element.current;
    const unique = crypto.randomUUID();
    const engineId = 'care-engine-' + unique;
    const viewportId = 'care-stack-' + unique;
    const groupId = 'care-tools-' + unique;
    let alive = true, engine, observer, manager;
    const { IMAGE_RENDERED, IMAGE_LOAD_ERROR, PRE_STACK_NEW_IMAGE, STACK_NEW_IMAGE } = cornerstone.Enums.Events;
    const markPending = () => { node.setAttribute('aria-busy', 'true'); };
    const loaded = () => {
      const viewport = runtime.current?.viewport;
      if (viewport?.getCornerstoneImage()?.imageId === viewport?.getCurrentImageId()) {
        node.removeAttribute('aria-busy');
      }
    };
    // The requested image ID changes before the pixel buffer does. Block new
    // drawings while these differ and never relabel the previously drawn frame.
    const guard = event => {
      if (node.hasAttribute('aria-busy')) event.stopImmediatePropagation();
    };
    const update = () => {
      const state = runtime.current;
      if (!alive || !state?.current) return;
      const viewport = state.viewport;
      if (viewport.getCornerstoneImage()?.imageId !== viewport.getCurrentImageId()) return;
      const window = readWindow(viewport);
      if (!window) return;
      // vtk rejects a zero-width color range. Keep the displayed control
      // aligned with the smallest non-degenerate window this renderer supports.
      if (window.width < 2) {
        writeWindow(viewport, window, !!viewport.getProperties().invert);
        return;
      }
      const index = viewport.getCurrentImageIdIndex();
      if (state.current.ids[index] !== viewport.getCurrentImageId()) return;
      setIndex(index);
      setView({ ...window, outline: projectOutline(viewport, state.outline), zoom: Math.round(viewport.getZoom() * 100),
        invert: !!viewport.getProperties().invert, directions: stackDirections(viewport, state.current.instances[index]) });
    };
    const failed = event => {
      const viewport = runtime.current?.viewport;
      if (!viewport || event.detail?.imageId !== viewport.getCurrentImageId()) return;
      stop();
      setError('Could not retrieve this image. Reopen the study or choose another series.');
    };
    (async () => {
      try {
        await initialize();
        if (!alive) return;
        engine = new cornerstone.RenderingEngine(engineId);
        engine.enableElement({ viewportId, type: cornerstone.Enums.ViewportType.STACK, element: node,
          defaultOptions: { background: [0, 0, 0] } });
        const viewport = engine.getViewport(viewportId);
        const group = tools.ToolGroupManager.createToolGroup(groupId);
        stackTools.forEach(tool => {
          const config = tool === tools.LengthTool ? { actions: null }
            : tool === tools.StackScrollTool ? { debounceIfNotLoaded: false }
            : tool === tools.ArrowAnnotateTool ? {
              getTextCallback: done => {
                const labels = new Set(tools.annotation.state.getAllAnnotations()
                  .filter(item => item.metadata?.referencedImageId === viewport.getCurrentImageId())
                  .map(item => item.data.label));
                const letter = Array.from('ABCDEFGHIJKLMNOPQRSTUVWXYZ').find(name => !labels.has(name));
                done(letter || 'Arrow ' + labels.size);
              },
              changeTextCallback: annotation => {
                setTab('marks');
                setLeft(false);
                setRight(true);
                requestAnimationFrame(() => document.getElementById('arrow-' + annotation.annotationUID)?.focus());
              },
            } : {};
          group.addTool(tool.toolName, config);
        });
        group.addViewport(viewportId, engineId);
        bindTools(group, stackTools, 'WindowLevel');
        manager = createMarks(node, (marks, undo) => {
          setMarks(marks);
          setCanUndo(undo);
        });
        runtime.current = { viewport, group, manager, update, pending: Promise.resolve() };
        node.addEventListener(PRE_STACK_NEW_IMAGE, markPending);
        node.addEventListener(STACK_NEW_IMAGE, loaded);
        node.addEventListener('mousedown', guard, true);
        node.addEventListener('touchstart', guard, true);
        node.addEventListener(IMAGE_RENDERED, update);
        cornerstone.eventTarget.addEventListener(IMAGE_LOAD_ERROR, failed);
        observer = new ResizeObserver(() => {
          if (!alive || !node.clientWidth || !node.clientHeight) return;
          // Cornerstone's keepCamera preserves absolute scale, which crops a
          // fitted scan as the report pane opens. Keep the user's zoom relative
          // to the new fit while preserving their focal point and rotation.
          const zoom = runtime.current?.current ? viewport.getZoom() : null;
          engine.resize(false, true);
          if (zoom != null && Number.isFinite(zoom) && zoom > 0) viewport.setZoom(zoom);
          viewport.render();
        });
        observer.observe(node);
        const rows = await metadata();
        if (!alive) return;
        const found = buildSeries(rows);
        if (!found.length) throw new Error('No image series are available in this study.');
        setSeries(found);
        setSelected(found.find(item => item.supported) || found[0]);
      } catch (failure) {
        if (alive) { setError(failure.message); setLoading(''); }
      }
    })();
    return () => {
      alive = false;
      observer?.disconnect();
      node.removeEventListener(PRE_STACK_NEW_IMAGE, markPending);
      node.removeEventListener(STACK_NEW_IMAGE, loaded);
      node.removeEventListener('mousedown', guard, true);
      node.removeEventListener('touchstart', guard, true);
      node.removeEventListener(IMAGE_RENDERED, update);
      cornerstone.eventTarget.removeEventListener(IMAGE_LOAD_ERROR, failed);
      manager?.dispose();
      runtime.current = null;
      tools.ToolGroupManager.destroyToolGroup(groupId);
      engine?.destroy();
      tools.annotation.state.removeAllAnnotations();
      wadors.metaDataManager.purge();
      cornerstone.cache.purgeCache();
      metadataRequests.clear();
    };
  }, [expired]);

  useEffect(() => {
    function receive(event: MessageEvent) {
      const openImage = event.data?.type === 'care-imaging:open-image';
      if (window.parent === window || event.source !== window.parent || event.origin !== window.location.origin ||
          (!openImage && event.data?.type !== 'care-imaging:restore-key-image') || expired) return;
      const { sessionId, studyId, seriesUID, sopUID, presentation } = event.data;
      const session = context();
      if (session.sessionId !== sessionId || session.studyId !== studyId ||
          Date.parse(session.expiresAt) <= Date.now()) return;
      const reply = (error?: string) => window.parent.postMessage({
        type: 'care-imaging:restore-result', sessionId, studyId, seriesUID, sopUID, ok: !error, error,
      }, window.location.origin);
      if (!ready || capturing || restore.current || tools.state.isInteractingWithTool) {
        return reply('Finish your current action and wait for this study to load.');
      }
      const target = series.find(item => item.supported && item.uid === seriesUID &&
        item.instances.some(instance => tag(instance, '00080018') === sopUID));
      if (!target || (!openImage && (!validPresentation(presentation) ||
          (presentation.contour && target.modality !== 'CT')))) return reply('This image is unavailable in this study.');
      stop();
      select('WindowLevel');
      setMPR(false);
      setLoading(openImage ? 'Opening source image…' : 'Restoring report image…');
      restore.current = {
        target, presentation: openImage ? null : presentation, reply,
        index: target.instances.findIndex(instance => tag(instance, '00080018') === sopUID),
      };
      if (selected === target) setRetry(value => value + 1);
      else setSelected(target);
    }
    window.addEventListener('message', receive);
    return () => window.removeEventListener('message', receive);
  });

  useEffect(() => {
    const state = runtime.current;
    if (!selected || !state) return;
    let alive = true;
    const { viewport, manager } = state;
    const request = restore.current;
    restore.current = null;
    const saved = request?.target === selected ? request.presentation : null;
    const previous = state.current?.instances[viewport.getCurrentImageIdIndex()];
    state.current = null;
    state.outline = undefined;
    setShowOutline(true);
    state.target = null;
    manager.setSeries([]);
    setMarks([]);
    setView(null);
    setIndex(0);
    setError('');
    if (!selected.supported) {
      setLoading('');
      setError('Unsupported series. Select a supported single-frame grayscale CT, MR, DX or CR series.');
      return;
    }
    setLoading('Loading images…');
    // Serialize series changes with any pending image. Older loads cannot
    // replace the selected stack or leave another series visible underneath.
    state.pending = state.pending.then(async () => {
      if (!alive) return;
      const first = request?.target === selected ? request.index : initialSlice(selected.instances, previous);
      await viewport.setStack(selected.ids, first);
      if (!alive) return;
      if (viewport.getCornerstoneImage()?.imageId !== selected.ids[first] ||
          viewport.getCurrentImageId() !== selected.ids[first]) throw new Error('Missing pixels');
      viewport.resetCamera();
      viewport.setRotation(0);
      const instance = selected.instances[first];
      const inverse = tag(instance, '00280004') === 'MONOCHROME1';
      // Cornerstone already applied the photometric interpretation. Do not
      // double-invert a DX INVERSE presentation LUT or overwrite its transfer function.
      if (!inverse) viewport.resetProperties();
      state.initialWindow = dicomWindow(instance) || readWindow(viewport);
      if (state.initialWindow) writeWindow(viewport, state.initialWindow, inverse);
      state.current = selected;
      manager.setSeries(selected.ids);
      if (saved) {
        viewport.setRotation(saved.rotation);
        if (saved.zoom != null) viewport.setZoom(saved.zoom);
        if (saved.center) {
          const { position, focalPoint } = viewport.getCamera();
          const focus = viewport.getImageData().imageData.indexToWorld([...saved.center, 0]);
          viewport.setCamera({ focalPoint: focus, position: position.map((x, i) => x + focus[i] - focalPoint[i]) });
        }
        writeWindow(viewport, saved, saved.invert);
        manager.restore(viewport, saved);
        if (saved.contour) state.outline = { imageId: selected.ids[first], points: saved.contour };
      }
      viewport.render();
      state.update();
      setLoading('');
      if (saved) setTab(saved.marks.length ? 'marks' : 'display');
      if (request?.target === selected) request.reply();
    }).catch(() => {
      if (alive) {
        request?.reply('Could not restore the report image.');
        setError('Unable to load image pixels. Reopen this study in CARE.');
        setLoading('');
      }
    });
    return () => { alive = false; };
  }, [selected, retry]);

  function select(name) {
    const state = runtime.current;
    const measuring = MARK_TOOLS.some(tool => tool.toolName === name);
    if (!ready || !state || (mpr && measuring) || (name === 'StackScroll' && count < 2)) return;
    stop();
    runtime.current?.manager.cancel();
    bindTools(state.group, stackTools, name);
    setActive(name);
    if (measuring) {
      setTab('marks');
      if (window.innerWidth >= 1120 && (left || right)) setRight(true);
    } else if (name === 'WindowLevel') setTab('display');
  }

  function choose(item) {
    if (compact) setLeft(false);
    if (selected === item || loading) return;
    stop();
    select('WindowLevel');
    setMPR(false);
    setLoading('Loading series…');
    setSelected(item);
  }

  // Only the newest pending scrub position needs decoding. Cine waits for a
  // frame to finish, so a slow archive never creates an unbounded backlog.
  function go(target, auto = false) {
    const state = runtime.current;
    if (!ready || mpr || state?.current !== selected) return;
    if (!auto) { stop(); state.manager.cancel(); }
    state.target = clamp(target, 0, count - 1);
    if (!state.moving) {
      state.moving = true;
      state.pending = state.pending.then(async () => {
        while (state === runtime.current && state.current === selected && state.target !== null) {
          const next = state.target;
          state.target = null;
          await state.viewport.setImageIdIndex(next);
          if (state !== runtime.current || state.current !== selected) return;
          if (state.viewport.getCurrentImageIdIndex() === next &&
              state.viewport.getCornerstoneImage()?.imageId !== selected.ids[next]) throw new Error('Missing pixels');
          state.viewport.render();
        }
      }).catch(() => {
        if (state === runtime.current && state.current === selected) {
          stop();
          setError('Could not load the selected image. Reopen this study in CARE.');
        }
      }).finally(() => { state.moving = false; });
    }
    return state.pending;
  }

  const step = delta => {
    if (projectionViews) {
      choose(series[clamp(series.indexOf(selected) + delta, 0, series.length - 1)]);
      return;
    }
    const state = runtime.current;
    if (state) go((state.target ?? state.viewport.getCurrentImageIdIndex()) + delta);
  };
  const toggle = () => { if (ready && !mpr && count > 1) setPlaying(value => !value); };
  useEffect(() => {
    if (!playing || !ready || mpr) return;
    const timer = setInterval(() => {
      const state = runtime.current;
      if (state && !state.moving) go((state.viewport.getCurrentImageIdIndex() + 1) % count, true);
    }, 1000 / fps);
    return () => clearInterval(timer);
  }, [playing, fps, ready, mpr, selected]);

  function toggleMPR() {
    if (!canMPR) return;
    select('WindowLevel');
    if (compact) { setLeft(false); setRight(false); }
    setMPR(value => !value);
  }
  const setWindow = (values, invert = view.invert) => {
    if (!ready) return;
    writeWindow(runtime.current.viewport, values, invert);
    runtime.current.update();
  };
  const fit = () => {
    const viewport = runtime.current.viewport;
    viewport.resetCamera();
    viewport.render();
  };
  const reset = () => {
    if (!ready) return;
    stop();
    const viewport = runtime.current.viewport;
    const inverse = tag(selected.instances[index], '00280004') === 'MONOCHROME1';
    if (!inverse) viewport.resetProperties();
    viewport.setRotation(0);
    fit();
    const native = dicomWindow(selected.instances[index]) || runtime.current.initialWindow;
    if (native) setWindow(native, inverse);
    if (mpr) setMPRReset(v => v+1);
  };
  const rotate = () => {
    const viewport = runtime.current.viewport;
    viewport.setRotation((viewport.getRotation() + 90) % 360);
    viewport.render();
  };
  const toggleFocus = () => {
    const focus = left || right;
    setLeft(!focus);
    setRight(!focus && !compact);
  };
  const toggleLeft = () => { setLeft(!left); if (compact) setRight(false); };
  const toggleRight = () => { setRight(!right); if (compact) setLeft(false); };

  useEffect(() => {
    const keydown = event => {
      if (event.target.closest?.('input,select,textarea,[contenteditable=true]') || expired || event.altKey) return;
      const key = event.key.toLowerCase();
      if (event.metaKey || event.ctrlKey) {
        if (key === 'z' && !mpr && canUndo && !event.shiftKey) {
          event.preventDefault();
          runtime.current.manager.undo();
        }
        return;
      }
      const name = toolList.find(([, , k]) => key === k.toLowerCase())?.[0];
      const actions = {
        arrowright: () => step(1), arrowdown: () => step(1), arrowleft: () => step(-1), arrowup: () => step(-1),
        home: () => go(0), end: () => go(count-1), ' ': toggle, i: () => setWindow(view, !view.invert),
        c: () => { if (mpr) select('Locate'); }, f: toggleFocus, r: reset, m: toggleMPR, o: () => setOverlays(!overlays), '?': () => setHelp(!help),
        escape: () => {
          setHelp(false); stop(); runtime.current?.manager.cancel();
          if (compact) { setLeft(false); setRight(false); }
        },
      };
      if (!ready || (!name && !actions[key])) return;
      event.preventDefault();
      if (name) select(name);
      else if (!event.repeat || key.startsWith('arrow')) actions[key]();
    };
    window.addEventListener('keydown', keydown);
    return () => window.removeEventListener('keydown', keydown);
  });

  if (expired) return <main className="care-ohif"><div className="care-viewer-status" role="alert">
    This viewing session has expired or was ended in CARE. Close the viewer and reopen the study in CARE.
  </div></main>;

  const source = selected?.instances[index];
  const visibleMarks = marks.filter(mark => mark.index === index).length;
  const name = tag(source, '00100010');
  const patient = typeof name === 'string' ? name : name.Alphabetic;
  return <main className="care-ohif" data-testid="care-ohif-workstation">
    {window.self === window.top && <header className="care-detached">
      <strong>{patient?.replaceAll('^', ' ') || 'CARE imaging'}</strong>
      <span>{tag(source, '00081030')}</span>
      <span>Session managed in CARE</span>
    </header>}
    <Toolbar {...{ active, select, projection, count, mpr, canMPR, toggleMPR, reset, rotate, overlays, left, right, toggleLeft, toggleRight, toggleFocus }}
      disabled={!ready} invert={!!view?.invert !== (tag(source, '00280004') === 'MONOCHROME1')} toggleInvert={() => setWindow(view, !view.invert)}
      toggleOverlays={() => setOverlays(!overlays)} focus={!left && !right}/>
    <div className="care-viewer-body">
      {compact && (left || right) && <button className="care-shade" aria-label="Dismiss panel" onClick={() => { setLeft(false); setRight(false); }}/>}
      {left && <SeriesPanel {...{series, selected, choose}} close={toggleLeft}/>}
      <section className="care-image-region" aria-label="DICOM image">
        <div className="care-stage">
          <div ref={element} className="care-image" data-testid="dicom-viewport" tabIndex={0}
            style={{ visibility: ready && !mpr ? 'visible' : 'hidden' }}
            onPointerDown={event => { stop(); event.currentTarget.focus({preventScroll:true}); setHelp(false); }}
            onWheel={stop} onContextMenu={event => event.preventDefault()}/>
          {hasOutline && showOutline && <svg className="care-outline" aria-label="CareAI suggested outline" role="img">
            <polygon points={view.outline.map(p => p.join(',')).join(' ')} />
          </svg>}
          {hasOutline && !right && <button className="care-outline-toggle"
            aria-pressed={showOutline} onClick={() => setShowOutline(!showOutline)}>
            {showOutline ? 'Hide outline' : 'Show outline'}
          </button>}
          {ready && !mpr && overlays && <Overlay {...{selected, index, view}}/>}
          {mpr && ready && <MPR series={selected} initialIndex={index} getImageId={imageId} activeTool={active} resetVersion={mprReset}
            view={view} setWindow={setWindow} overlays={overlays}/>}
          {loading && <div className="care-viewer-status" role="status">{loading}</div>}
          {error && <div className="care-viewer-status care-viewer-error" role="alert">{error}
            {selected?.supported && <button onClick={() => setRetry(n => n + 1)}>Retry series</button>}
          </div>}
        </div>
        {ready && projectionViews && <Projections {...{series, selected, choose}}/>}
        {!mpr && ready && count > 1 && <Playback {...{playing, toggle, fps, setFPS, index, count, go, step, stop}}/>}
        <Hints {...{active, help, mpr}} toggle={() => setHelp(!help)}>
        {reportEnabled && !right && <div className="care-quick-capture">
          {captureError && <p role="alert">{captureError}</p>}
          <button disabled={capturing || playing} onClick={addToReport}>
            <ImagePlus/>{capturing ? 'Capturing…' : 'Add to report'}
          </button>
        </div>}
        </Hints>
      </section>
      {right && <Inspector {...{tab, setTab, view, setWindow, mpr, fit, marks, canUndo}}
        outlineAction={hasOutline && <section className="care-outline-controls">
          <button aria-pressed={showOutline} onClick={() => setShowOutline(!showOutline)}>
            <span aria-hidden="true"/>{showOutline ? 'Hide outline' : 'Show outline'}
          </button>
          <p>CareAI suggestion · Image {index + 1}. Check the boundary against the source.</p>
        </section>}
        reportAction={reportEnabled &&
          <div className="care-capture">
            {captureError && <p role="alert">{captureError}</p>}
            <button onClick={addToReport} disabled={capturing || playing}
              title={playing ? 'Pause playback to capture' : 'Preview the current image with visible marks'}>
              <ImagePlus/>{capturing ? 'Capturing…' : 'Add to report'}
            </button>
            <small>{playing ? 'Pause playback to capture' : 'Image ' + (index + 1) + ' · ' +
              (visibleMarks || 'No') + ' visible ' + (visibleMarks === 1 ? 'mark' : 'marks')}</small>
          </div>}
        close={toggleRight} manager={runtime.current?.manager} instance={ready && selected.instances[index]}
        setZoom={zoom => {
          const viewport = runtime.current.viewport;
          viewport.setZoom(clamp(zoom, 10, 400)/100);
          viewport.render();
        }}
        navigate={async mark => {
          await go(mark.index);
          if (runtime.current?.current !== selected) return;
          runtime.current.manager.select(mark.id);
          if (compact) setRight(false);
        }}/>}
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
