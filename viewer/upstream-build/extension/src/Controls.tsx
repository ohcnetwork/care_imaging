import React, { useEffect, useRef, useState } from 'react';
import * as core from '@cornerstonejs/core';
import {
  ArrowDownUp, ArrowUpLeft, Box, ChevronLeft, ChevronRight, CircleDashed, Contrast, Crosshair, Eye, EyeOff,
  Hand, Info, Keyboard, Layers, LocateFixed, Maximize, Minimize, PanelLeft, PanelRight, Pause, Play, RotateCcw,
  RotateCw, Ruler, Scan, SlidersHorizontal, SunMoon, Trash2, Triangle, Undo2, X, ZoomIn, ZoomOut,
} from 'lucide-react';
import { clamp, dicomWindow, tag } from './imaging';
import { isProjection, spacingInfo } from './profile';

export const toolList = [
  ['WindowLevel', 'Window', 'W', Contrast, 'Drag horizontally for width, vertically for level.', 'Window / level'],
  ['Pan', 'Pan', 'P', Hand, 'Drag to move the image.'],
  ['Zoom', 'Zoom', 'Z', ZoomIn, 'Drag vertically to change magnification.'],
  ['StackScroll', 'Scroll', 'S', ArrowDownUp, 'Drag vertically to move through images.'],
  ['Length', 'Length', 'L', Ruler, 'Drag between two points to measure distance.', 'Measure length'],
  ['Angle', 'Angle', 'A', Triangle, 'Place the first point, the vertex, then the end point.'],
  ['EllipticalROI', 'ROI', 'E', CircleDashed, 'Drag from the center to measure an elliptical region.', 'Elliptical ROI'],
  ['Probe', 'Probe', 'V', Crosshair, 'Click to sample the pixel value.'],
  ['ArrowAnnotate', 'Arrow', 'T', ArrowUpLeft, 'Drag from tip to label. Change the label under Marks.'],
] as const;

function Action({ icon: Icon, label, title = label, pressed, disabled = false, onClick, children, ...props }: any) {
  return <button aria-label={label} title={title} aria-pressed={pressed} disabled={disabled}
    onClick={onClick} {...props}><Icon aria-hidden="true" />{children}</button>;
}

export function Toolbar({ active, select, disabled, mpr, canMPR, toggleMPR, invert, toggleInvert, rotate,
  reset, overlays, toggleOverlays, left, right, toggleLeft, toggleRight, focus, toggleFocus, projection, count }) {
  return <header className="care-viewer-tools" aria-label="Image tools">
    <div className="care-tool-strip">
      {toolList.slice(0, mpr ? 4 : undefined).map(([name, label, key, icon, help, full], index) =>
        name === 'StackScroll' && count < 2 ? null :
        <React.Fragment key={name}>
          {index === 4 && <i/>}
          <Action label={full || label} title={(full || label) + ' (' + key + ') · ' + help}
            icon={icon} pressed={active === name} disabled={disabled}
            onClick={() => select(name)} className="care-tool"><kbd>{key}</kbd><span>{label}</span></Action>
        </React.Fragment>)}
      {mpr && <Action label="Locate" title="Locate a point across all three planes (C)" icon={LocateFixed}
        pressed={active === 'Locate'} onClick={() => select('Locate')} className="care-tool">
        <kbd>C</kbd><span>Locate</span>
      </Action>}
    </div>
    <div className="care-utilities">
      <i/>
      <Action icon={SunMoon} label="Invert" title="Invert grayscale (I)" pressed={invert} disabled={disabled} onClick={toggleInvert} />
      <Action icon={RotateCw} label="Rotate" title="Rotate 90° clockwise" disabled={disabled || mpr} onClick={rotate} />
      <Action icon={overlays ? Eye : EyeOff} label="Overlays" title="Show or hide image details (O)" pressed={overlays} disabled={disabled} onClick={toggleOverlays}/>
      <Action icon={RotateCcw} label="Reset view" title="Reset view (R)" disabled={disabled} onClick={reset}/>
    </div>
    <div className="care-view-actions">
      {!projection && <Action icon={Box} label="MPR" title={mpr ? 'Return to stack (M)' : 'Multiplanar reconstruction (M)'}
        pressed={mpr} disabled={!canMPR} className="care-mpr-toggle" onClick={toggleMPR}><span>MPR</span></Action>}
      <i/>
      <Action label="Series panel" icon={PanelLeft} pressed={left} onClick={toggleLeft}/>
      <Action label="Details panel" icon={PanelRight} pressed={right} onClick={toggleRight}/>
      <Action label="Focus mode" title="Toggle focus mode (F)" icon={focus ? Minimize : Maximize} onClick={toggleFocus}/>
    </div>
  </header>;
}

function Preview({ series }) {
  const ref = useRef(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!series.supported) return;
    let active = true;
    const canvas = ref.current;
    const imageId = series.ids[Math.floor(series.ids.length / 2)];
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      observer.disconnect();
      core.utilities.loadImageToCanvas({ canvas, imageId, thumbnail: true, useCPURendering: true })
        .catch(() => { if (active) setFailed(true); });
    });
    observer.observe(canvas);
    return () => { active = false; observer.disconnect(); };
  }, [series]);
  return <div className="care-preview">
    {!series.supported ? 'Unsupported series' : failed ? 'Preview unavailable' : <canvas ref={ref} aria-hidden="true" />}
    <span>{series.modality} · {series.number}</span>
    <small><Layers/>{series.instances.length}</small>
  </div>;
}

export function SeriesPanel({ series, selected, choose, close }) {
  return <aside className="care-series" aria-label="Study series">
    <header><h2>Series <span>{series.length}</span></h2><Action icon={X} label="Close series" onClick={close}/></header>
    <div className="care-series-items">
      {series.map(item => <button key={item.key} onClick={() => choose(item)} aria-pressed={selected === item}>
        <Preview series={item}/><strong>{item.description}</strong>
      </button>)}
    </div>
  </aside>;
}

export function NumberField({ label, min, max, value, commit, disabled = false }) {
  const [draft, setDraft] = useState(null);
  return <input aria-label={label} type="number" inputMode={min < 0 ? 'numeric' : 'decimal'} min={min} max={max}
    disabled={disabled} value={draft ?? value} onChange={e => setDraft(e.target.value)}
    onKeyDown={e => {
      if (e.key === 'Enter') e.currentTarget.blur();
      if (e.key === 'Escape') { setDraft(null); e.stopPropagation(); }
    }}
    onBlur={() => {
      if (draft && Number.isFinite(Number(draft))) commit(clamp(Math.round(Number(draft)), min, max));
      setDraft(null);
    }}/>;
}

const ctPresets = [
  ['Brain', 80, 40], ['Bone', 2000, 400], ['Soft tissue', 400, 50],
  ['Lung', 1500, -600], ['Abdomen', 350, 50],
];

function Display({ instance, view, setWindow, setZoom, mpr, fit }) {
  const native = dicomWindow(instance);
  const modality = tag(instance, '00080060');
  const projection = isProjection(modality);
  const presets = modality === 'CT' ? ctPresets : [];
  const { calibrated, pixels } = spacingInfo(instance);
  const { width, level, zoom } = view;
  const preset = native && native.width === width && native.level === level ? 'native'
    : presets.find(([_, w, l]) => width === w && level === l)?.[0] ?? 'custom';
  const date = String(tag(instance, '00080020'));
  const thickness = tag(instance, '00180050');
  return <>
    <section>
      <h2><SlidersHorizontal/>Window &amp; level</h2>
      {(native || presets.length > 0) && <select aria-label="Window preset" value={preset} onChange={e => {
        if (e.target.value === 'native') return setWindow(native);
        const [, width, level] = presets.find(([name]) => name === e.target.value);
        setWindow({ width, level });
      }}>
        {native && <option value="native">DICOM default</option>}
        {presets.map(([name, w, l]) => <option key={name} value={name}>{name} · {w} / {l}</option>)}
        <option value="custom" disabled>Custom</option>
      </select>}
      <div className="care-voi">
        <label>Width<NumberField label="Window width" min={2} max={65536} value={width} commit={width => setWindow({width, level})}/></label>
        <label>Level<NumberField label="Window level" min={-65536} max={65536} value={level} commit={level => setWindow({width, level})}/></label>
      </div>
      {presets.length > 0 && <div className="care-quick">
        {presets.slice(0,3).map(([name, w, l]) => <button key={name} aria-pressed={w === width && l === level}
          onClick={() => setWindow({ width: w, level: l })}>{name}</button>)}
      </div>}
    </section>
    {!mpr && <section>
      <h2><ZoomIn/>Magnification <strong>{zoom}%</strong></h2>
      <div className="care-zoom">
        <Action icon={ZoomOut} label="Zoom out" onClick={() => setZoom(zoom / 1.25)}/>
        <input type="range" aria-label="Magnification" min={10} max={400} value={zoom} onChange={e => setZoom(Number(e.target.value))}/>
        <Action icon={ZoomIn} label="Zoom in" onClick={() => setZoom(zoom * 1.25)}/>
        <Action icon={Scan} label="Fit to view" onClick={fit}/>
      </div>
    </section>}
    <section>
      <h2><Info/>{mpr ? 'Source images' : 'Image details'}</h2>
      <dl>{[
        ['Modality', tag(instance, '00080060')],
        ['Study date', date.replace(/^(\d{4})(\d{2})(\d{2})$/, '$3/$2/$1')],
        ['Series', tag(instance, '00200011')],
        ['Dimensions', tag(instance, '00280011') + ' × ' + tag(instance, '00280010')],
        ['Pixel spacing', calibrated ? pixels.join(' × ') + ' mm' : 'Uncalibrated'],
        ...(projection ? [
          ['Projection', tag(instance, '00185101')],
          ['Calibration', calibrated ? tag(instance, '00280A02', 'Corrected') : 'Pixel units'],
        ] : [['Slice thickness', thickness ? thickness + ' mm' : '']]),
      ].map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value || '—'}</dd></div>)}</dl>
      {projection && <p>{calibrated ? 'Distances apply at the calibrated depth only.' :
        'No confirmed patient calibration. Distances are in pixels.'}</p>}
    </section>
  </>;
}

export function Inspector({ close, tab, setTab, marks, manager, canUndo, navigate, mpr, reportAction, outlineAction, ...props }) {
  return <aside className="care-inspector" aria-label="Image controls">
    <header>
      <button aria-pressed={tab === 'display'} onClick={() => setTab('display')}>Display</button>
      <button aria-pressed={tab === 'marks'} onClick={() => setTab('marks')}>Marks <span>{marks.length}</span></button>
      <Action icon={X} label="Close details" onClick={close}/>
    </header>
    <div className="care-inspector-scroll">
      {outlineAction}
      {tab === 'display' ? props.instance && <Display mpr={mpr} {...props}/> : <>
        <section>
          <h2><Ruler/>Measurements</h2>
          <p>{reportAction ? 'Only marks saved with a report image can be reopened.' : 'Marks are temporary. Closing the study removes them.'}</p>
          {mpr && <p>Return to the stack to review marks.</p>}
          {!marks.length && !mpr && <p>Use Length, Angle, ROI, Probe or Arrow to add a mark.</p>}
          {marks.map(mark => <div key={mark.id} className="care-mark" data-selected={mark.selected}>
            <button disabled={mpr} onClick={() => navigate(mark)}>
              <span>{mark.label} · Image {mark.index+1}</span>
              <strong>{mark.value}</strong><small>{mark.detail}</small>
            </button>
            {mark.tool === 'ArrowAnnotate' && <input
              key={mark.value} id={'arrow-' + mark.id} maxLength={64} aria-label="Arrow label"
              defaultValue={mark.value} onFocus={e => e.target.select()}
              onKeyDown={e => {
                if (e.key === 'Escape') e.currentTarget.value = mark.value;
                if (e.key === 'Enter' || e.key === 'Escape') e.currentTarget.blur();
              }}
              onBlur={e => {
                const value = e.currentTarget.value.trim() || mark.value;
                e.currentTarget.value = value;
                manager.label(mark.id, value);
              }}
            />}
            <Action icon={Trash2} label={'Delete ' + mark.label} disabled={mpr} onClick={() => manager.remove(mark.id)}/>
          </div>)}
          <div className="care-mark-actions">
            <button disabled={mpr || !canUndo} onClick={() => manager.undo()}><Undo2/>Undo</button>
            <button disabled={mpr || !marks.length} aria-label="Clear measurements" onClick={() => manager.clear()}>Clear all</button>
          </div>
        </section>
      </>}
    </div>
    {reportAction}
  </aside>;
}

export function Orientation({ directions }) {
  return <>{Object.entries(directions).map(([side, label]) =>
    <b key={side} className={'care-direction care-' + side}>{String(label)}</b>)}</>;
}

export function Overlay({ selected, index, view }) {
  const instance = selected.instances[index];
  const position = instance?.['00200032']?.Value;
  return <div className="care-image-overlay">
    <div><strong>{selected.description}</strong><br/>Series {selected.number} · {selected.modality}</div>
    <div>{tag(instance, '00280011')} × {tag(instance, '00280010')}
      {isProjection(selected.modality) && <><br/>{[tag(instance, '00185101'),
        !spacingInfo(instance).calibrated && 'Pixels only'].filter(Boolean).join(' · ')}</>}</div>
    <div>W {view.width} &nbsp; L {view.level}<br/>Zoom {view.zoom}%</div>
    <div>Image {index+1} of {selected.instances.length}<br/>
      {position?.length === 3 && 'Z ' + Number(position[2]).toFixed(1) + ' mm'}</div>
    <Orientation directions={view.directions}/>
  </div>;
}

// A projection study commonly has one image per series. Let clinicians switch
// views with the series drawer closed while keeping the scan at full height.
export function Projections({ series, selected, choose }) {
  return <nav className="care-projections" aria-label="X-ray views">
    {series.map(item => {
      const view = tag(item.instances[0], '00185101');
      const label = view === 'LL' ? 'Left lateral' : view === 'RL' ? 'Right lateral' : view || item.description;
      return <button key={item.key} onClick={() => choose(item)} aria-label={label + ' view'}
        title={item.description} aria-pressed={selected === item}>{label}</button>;
    })}
  </nav>;
}

export function Playback({ playing, toggle, fps, setFPS, index, count, go, step, stop }) {
  return <nav className="care-slice-controls" aria-label="Slice navigation">
    <Action icon={playing ? Pause : Play} label={playing ? 'Pause' : 'Play'} disabled={count < 2} pressed={playing} onClick={toggle}/>
    <select aria-label="Playback speed" value={fps} onChange={e => setFPS(Number(e.target.value))}>
      {[1, 3, 5, 10, 15, 24].map(n => <option key={n} value={n}>{n} fps</option>)}
    </select>
    <i/>
    <Action icon={ChevronLeft} label="Previous image" disabled={!index} onClick={() => step(-1)}/>
    <input aria-label="Image slider" type="range" min={1} max={count} value={index+1} disabled={count < 2}
      onPointerDown={stop} onChange={e => go(Number(e.target.value)-1)}/>
    <Action icon={ChevronRight} label="Next image" disabled={index === count-1} onClick={() => step(1)}/>
    <div onFocus={stop}><NumberField label="Image number" min={1} max={count} value={index+1} commit={value => go(value-1)}/> / {count}</div>
  </nav>;
}

export function Hints({ active, help, toggle, mpr, children }) {
  return <footer className="care-hints">
    <span>{active === 'Locate' ? 'Click any image to locate the same point in all planes.' : toolList.find(([id]) => id === active)[4]}</span>
    <span>Wheel to scroll · Right drag to zoom</span>
    {children}
    <button aria-expanded={help} onClick={toggle}><Keyboard/>Shortcuts</button>
    {help && <section>
      <header><h2>Keyboard shortcuts</h2><Action icon={X} label="Close shortcuts" onClick={toggle}/></header>
      <dl>{[...toolList.map(([,name,key]) => [name, key]), ['Previous / next', '← →'], ['First / last', 'Home End'],
        ['Play / pause','Space'], ['Undo mark', '⌘ / Ctrl Z'], ['Invert','I'], ['Reset','R'], ['Overlays','O'], ['Focus mode','F'], ['MPR','M'], ['Locate in MPR', 'C']].map(
          ([name, key]) => <div key={name}><dt>{name}</dt><dd><kbd>{key}</kbd></dd></div>)}</dl>
      <p>Middle drag pans. Right drag zooms. {mpr ? 'Scroll inside each plane independently.' : 'Marks last only for this viewing session.'}</p>
    </section>}
  </footer>;
}
