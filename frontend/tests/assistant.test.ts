import assert from "node:assert/strict";
import test from "node:test";
import {
  connectAssistant,
  modelKey,
  reportFrames,
  resolveModel,
  representativeFrames,
  type StudyProgress,
  type Capabilities,
} from "../src/features/ai/reportAssistant";

const base = "/api/care_imaging/native/service-requests/order/";
const notesAllowed = { can_draft: true, can_review: false };
const assignment = { provider: "Local model", model: "vision-test" };
const suggestion = { text: "Reference marker", box: [250, 450, 380, 530] };
function image(index: number) {
  return {
    series_uid: "1.2.3",
    sop_uid: "1.2.3." + index,
    index,
    findings: [{ ...suggestion }],
  };
}
test("repeated findings prefer a localized source and keep separate series", () => {
  const images = [
    { ...image(1), findings: [{ text: "Reference marker.", box: [] }] },
    image(2),
    image(3),
    { ...image(4), series_uid: "1.2.4" },
  ];
  assert.deepEqual(
    representativeFrames(images).map((f) => f.index),
    [2, 4],
  );
});

test("identical descriptions at two different sites keep both marks", () => {
  const first = image(1);
  first.findings.push({ text: suggestion.text, box: [230, 50, 310, 150] });
  const result = representativeFrames([first, image(2)]);
  assert.equal(result.length, 1);
  assert.equal(result[0].findings.length, 2);
});

// Simulate a 128-image CT that arrived in reverse anatomical order.
function volumeFrames(): StudyProgress["frames"] {
  return Array.from({ length: 128 }, (_, i) => {
    const number = 128 - i;
    const frame = image(i + 1);
    if (number !== 88) frame.findings = [];
    if (![85, 87, 88, 91].includes(number)) return frame;
    return {
      ...frame,
      key_image: {
        number,
        spacing_mm: 2.5,
        role: number === 88 ? "target" : "context",
      },
    };
  });
}

test("report frames retain the source IDs and order context around the target", () => {
  const frames = volumeFrames();
  const selected = reportFrames(frames, true);
  assert.deepEqual(
    selected.map((frame) => [
      frame.key_image?.number,
      frame.index,
      frame.sop_uid,
    ]),
    [
      [85, 44, "1.2.3.44"],
      [87, 42, "1.2.3.42"],
      [88, 41, "1.2.3.41"],
      [91, 38, "1.2.3.38"],
    ],
  );
  assert.deepEqual(
    selected.map((frame) => frame.findings),
    [[], [], [suggestion], []],
  );
  assert.deepEqual(frames, volumeFrames());
  assert.throws(() => reportFrames(frames, false), /Invalid key image/);
  const unmarked = [image(1), image(2)];
  assert.deepEqual(reportFrames(unmarked, true), [image(1)]);
});

test("report frames reject ambiguous targets, mixed series and inconsistent CT metadata", () => {
  const invalid = (change: (frames: StudyProgress["frames"]) => void) => {
    const frames = volumeFrames();
    change(frames);
    assert.throws(() => reportFrames(frames, true), /Invalid key image/);
  };
  invalid((frames) => {
    frames[37].series_uid = "1.2.4";
  });
  invalid((frames) => {
    frames[37].key_image!.role = "target";
  });
  invalid((frames) => {
    frames[40].key_image!.role = "context";
  });
  invalid((frames) => {
    frames[40].findings = [];
  });
  invalid((frames) => {
    frames[37].findings = [suggestion];
  });
  invalid((frames) => {
    frames[0].findings = [suggestion];
  });
  invalid((frames) => {
    frames[0].key_image = { number: 128, role: "context", spacing_mm: 2.5 };
  });
  for (const number of [0, 129, 88, 85.5]) {
    invalid((frames) => {
      frames[37].key_image!.number = number;
    });
  }
  invalid((frames) => {
    frames[37].key_image!.spacing_mm = 2;
  });
  for (const spacing of [0, -1, 101, Infinity]) {
    invalid((frames) => {
      for (const frame of frames) {
        if (frame.key_image) frame.key_image.spacing_mm = spacing;
      }
    });
  }
});

test("an explicit draft request verifies every source before uploading and resumes failed uploads", async (t) => {
  const origin = "https://care.example.test";
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: { location: { origin }, localStorage: { getItem: () => null } },
  });
  t.after(() => Reflect.deleteProperty(globalThis, "window"));
  let current: StudyProgress | undefined;
  let refresh = 0;
  let controller = new AbortController();
  let calls = 0;
  let fail = true;
  let result: object | undefined;
  const first = image(1);
  const second = {
    ...image(2),
    findings: [{ text: "Different marker", box: [] }],
  };
  const tasks: unknown[] = [];
  t.mock.method(
    globalThis,
    "fetch",
    async (url: string, options: RequestInit) => {
      assert.equal(options.method, "POST");
      assert.equal(options.credentials, "include");
      assert.equal(options.signal, controller.signal);
      if (options.body instanceof FormData) {
        assert.equal(url, origin + base + "key-images/");
        assert.equal(current?.frames.length, 2);
        const form = options.body;
        const file = form.get("sop_uid") === first.sop_uid ? 1 : 2;
        assert.equal(form.get("series_uid"), first.series_uid);
        assert.equal(form.get("report_id"), "report");
        assert.equal(form.get("session_id"), "grant");
        assert.equal(
          form.get("suggested_regions"),
          file === 1 ? "[[250,450,380,530]]" : "[]",
        );
        assert.equal(form.has("image"), false);
        if (file === 2 && fail) throw new Error("offline");
        calls++;
        return Response.json({ id: "file-" + file, report_id: "report" });
      }
      assert.equal(url, origin + base + "imaging-ai/");
      const task = JSON.parse(String(options.body));
      tasks.push(task);
      return Response.json(
        result ?? {
          ...assignment,
          total: 2,
          frames: [task.offset === 0 ? first : second],
        },
      );
    },
  );
  const connect = (enabled = true) =>
    connectAssistant({
      base,
      sessionId: "grant",
      data: {
        ...assignment,
        ...notesAllowed,
        findings: enabled,
        max_images: 1,
        total: 2,
        modality: "MR",
      },
      current,
      publish(report, frames, files) {
        assert.equal(report, "report");
        current = { scope: "demo", frames, files };
      },
      refresh: async () => {
        refresh++;
      },
    });
  assert.equal(connect(false).analyze, undefined);
  assert.equal(tasks.length, 0);
  await assert.rejects(
    connect().analyze!("report", controller.signal),
    /offline/,
  );
  assert.equal(refresh, 1);
  assert.equal(calls, 1);
  fail = false;
  assert.deepEqual(await connect().analyze!("report", controller.signal), [
    { fileId: "file-1", findings: ["Reference marker"] },
    { fileId: "file-2", findings: ["Different marker"] },
  ]);
  assert.equal(calls, 2);
  assert.equal(refresh, 2);
  result = { ...assignment, draft: "Marker." };
  assert.equal(await connect().draft!("Marker.", controller.signal), "Marker.");
  const common = { ...assignment, session_id: "grant", consent: true };
  assert.deepEqual(tasks, [
    { ...common, task: "findings", offset: 0 },
    { ...common, task: "findings", offset: 1 },
    { ...common, task: "draft", notes: "Marker." },
  ]);
  current = undefined;
  for (const invalid of [
    { total: 2, frames: [] },
    { total: 3, frames: [first] },
    { total: 2, frames: [image(2)] },
    { total: 2, frames: [{ ...first, sop_uid: "" }] },
    {
      total: 2,
      frames: [{ ...first, findings: [{ ...suggestion, box: [0, 1, 1, 0] }] }],
    },
    { total: 2, frames: [first], model: "changed" },
    { total: 2, frames: [{ ...first, findings: undefined, quality: "clear" }] },
  ]) {
    result = { ...assignment, ...invalid };
    await assert.rejects(connect().analyze!("report", controller.signal));
  }
  controller = new AbortController();
  result = { ...assignment, total: 2, frames: [first] };
  controller.abort();
  await assert.rejects(connect().analyze!("report", controller.signal), {
    name: "AbortError",
  });
  assert.equal(calls, 2);
});

test("each clinic's configured models retain their own limits and tasks", () => {
  const primary = {
    ...assignment,
    findings: true,
    ...notesAllowed,
    max_images: 4,
    modality: "CT" as const,
    total: 9,
  };
  const other = {
    ...assignment,
    provider: "Clinic",
    findings: false,
    ...notesAllowed,
    max_images: 1,
  };
  const second = {
    ...assignment,
    model: "other",
    findings: true,
    ...notesAllowed,
    max_images: 2,
  };
  const catalog = { ...primary, alternatives: [other, second] };
  assert.equal(resolveModel(primary)?.choices.length, 1);
  assert.equal(resolveModel(catalog)?.data.provider, primary.provider);
  const selected = resolveModel(catalog, modelKey(other))!;
  assert.equal(selected.data.provider, other.provider);
  assert.equal(selected.data.max_images, 1);
  assert.equal(selected.data.findings, false);
  assert.equal(selected.data.total, primary.total);
  assert.equal(selected.choices.length, 3);
  assert.equal(
    resolveModel({ ...primary, alternatives: [second, other] }, modelKey(other))
      ?.data.provider,
    other.provider,
  );
  assert.equal(resolveModel(primary, modelKey(other)), undefined);
  assert.equal(
    resolveModel(catalog, modelKey({ ...other, model: second.model })),
    undefined,
  );
});

const localReport = {
  provider: "Local processor",
  model: "Nodule report",
  max_images: 512,
  volume: true,
  ct_task: "nodule_report" as const,
  findings: true,
  can_draft: false,
  can_review: false,
};
const notesOnly = {
  ...assignment,
  findings: false,
  can_draft: true,
  can_review: false,
  max_images: 0,
};
const study = { modality: "CT" as const, total: 512 };

test("configured default wins over a sole lung workflow and a local-only study needs no text provider", () => {
  const remoteFirst = {
    ...study,
    ...notesOnly,
    alternatives: [localReport],
  };
  assert.deepEqual(resolveModel(remoteFirst)?.data, { ...study, ...notesOnly });
  const localOnly = { ...study, ...localReport };
  assert.deepEqual(resolveModel(localOnly)?.data, localOnly);
  assert.deepEqual(
    resolveModel(remoteFirst, modelKey(localReport))?.data,
    localOnly,
  );
  assert.equal(resolveModel(localOnly, modelKey(notesOnly)), undefined);
  assert.equal(resolveModel({ ...localOnly, total: 511 }), undefined);
  assert.equal(resolveModel({ ...localOnly, modality: "MR" }), undefined);
});

test("switching from a configured CT default isolates volume, preview and note permissions", async (t) => {
  const previews = {
    ...notesOnly,
    model: "vision",
    max_images: 1,
    findings: true,
    can_draft: false,
  };
  const both = { ...previews, model: "vision-plus-notes", can_draft: true };
  const catalog = {
    ...study,
    ...localReport,
    alternatives: [notesOnly, previews, both],
  };
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: {
      location: { origin: "https://care.example.test" },
      localStorage: { getItem: () => null },
    },
  });
  t.after(() => Reflect.deleteProperty(globalThis, "window"));
  const calls: unknown[] = [];
  t.mock.method(
    globalThis,
    "fetch",
    async (_url: string, options: RequestInit) => {
      const body = JSON.parse(String(options.body));
      calls.push(body);
      if (body.task === "draft")
        return Response.json({ ...assignment, draft: "Edited" });
      const total = body.provider === localReport.provider ? 512 : 1;
      return Response.json({
        provider: body.provider,
        model: body.model,
        total,
        frames: Array.from({ length: total }, (_, i) => ({
          ...image(i + 1),
          findings: [],
        })),
      });
    },
  );
  function connect(selected?: string) {
    const { data } = resolveModel(catalog, selected)!;
    return connectAssistant({
      base,
      sessionId: "session",
      data,
      publish: () => {},
      refresh: async () => assert.fail(),
    });
  }
  const local = connect();
  assert.equal(local.draft, undefined);
  const notes = connect(modelKey(notesOnly));
  assert.equal(notes.analyze, undefined);
  assert.equal(notes.volume, undefined);
  const preview = connect(modelKey(previews));
  assert.equal(preview.draft, undefined);
  assert.equal(preview.volume, undefined);
  assert.ok(preview.analyze);
  const full = connect(modelKey(both));
  assert.ok(full.draft && full.analyze);
  assert.deepEqual(calls, []);
  const signal = new AbortController().signal;
  assert.deepEqual(await local.analyze!("report", signal), []);
  assert.equal(await notes.draft!("Notes", signal), "Edited");
  // One preview out of 512 must not be treated as a complete volume.
  await assert.rejects(preview.analyze("report", signal), /Incomplete study/);
  assert.deepEqual(calls, [
    {
      session_id: "session",
      provider: localReport.provider,
      model: localReport.model,
      ct_task: "nodule_report",
      consent: true,
      task: "findings",
      offset: 0,
    },
    {
      session_id: "session",
      ...assignment,
      consent: true,
      task: "draft",
      notes: "Notes",
    },
    {
      session_id: "session",
      provider: previews.provider,
      model: previews.model,
      consent: true,
      task: "findings",
      offset: 0,
    },
  ]);
});

test("missing permissions, incomplete CT tasks and zero capacity for preview tasks disable the assistant", () => {
  const catalog = { ...study, ...notesOnly };
  const invalid = [
    { ...localReport, provider: {} },
    { ...localReport, can_draft: undefined },
    { ...localReport, can_review: undefined },
    { ...localReport, ct_task: undefined },
    { ...localReport, volume: "true" },
    { ...notesOnly, findings: true },
    { ...notesOnly, can_review: true },
    { ...localReport, can_review: true },
    { ...localReport, can_draft: true },
    { ...localReport, findings: false },
  ];
  function unavailable(value: unknown) {
    // Simulate an invalid discovery response received over the network.
    assert.equal(resolveModel(value as Capabilities), undefined);
  }
  for (const choice of invalid)
    unavailable({ ...catalog, alternatives: [choice] });
  unavailable({
    ...catalog,
    can_draft: undefined,
    alternatives: [localReport],
  });
  unavailable({ ...catalog, can_draft: false, can_review: true });
});

test("drafting uses only the selected destination and rejects a response from the primary", async (t) => {
  const origin = "https://care.example.test";
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: { location: { origin }, localStorage: { getItem: () => null } },
  });
  t.after(() => Reflect.deleteProperty(globalThis, "window"));
  const alt = {
    provider: "Clinic",
    model: "writer",
    ...notesAllowed,
    max_images: 1,
    findings: false,
  };
  const catalog = {
    ...assignment,
    total: 3,
    modality: "CT" as const,
    ...notesAllowed,
    max_images: 2,
    findings: true,
    alternatives: [alt],
  };
  const { data } = resolveModel(catalog, modelKey(alt))!;
  const assistant = connectAssistant({
    base,
    sessionId: "session",
    data,
    publish: assert.fail,
    refresh: async () => assert.fail(),
  });
  assert.equal(assistant.analyze, undefined);
  let correct = true;
  t.mock.method(
    globalThis,
    "fetch",
    async (_url: string, options: RequestInit) => {
      assert.deepEqual(JSON.parse(String(options.body)), {
        provider: alt.provider,
        model: alt.model,
        session_id: "session",
        consent: true,
        task: "draft",
        notes: "sample",
      });
      return Response.json({
        ...(correct ? alt : assignment),
        draft: "Draft text",
      });
    },
  );
  const controller = new AbortController();
  assert.equal(
    await assistant.draft!("sample", controller.signal),
    "Draft text",
  );
  correct = false;
  await assert.rejects(
    assistant.draft!("sample", controller.signal),
    /model changed/,
  );
});

test("a local volume travels as one request and never needs a text assignment", async (t) => {
  const origin = "https://care.example.test";
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: { location: { origin }, localStorage: { getItem: () => null } },
  });
  t.after(() => Reflect.deleteProperty(globalThis, "window"));
  const volume = {
    provider: "Local",
    model: "3D",
    ct_task: "detection" as const,
    volume: true,
    findings: true,
    max_images: 12,
    can_review: false,
    can_draft: false,
  };
  const catalog = {
    ...assignment,
    total: 12,
    modality: "CT" as const,
    max_images: 8,
    ...notesAllowed,
    findings: false,
    alternatives: [volume],
  };
  const key = modelKey(volume);
  assert.equal(resolveModel({ ...catalog, total: 13 }, key), undefined);
  assert.deepEqual(resolveModel({ ...catalog, model: "replaced" }, key)?.data, {
    ...volume,
    total: 12,
    modality: "CT",
  });
  const { data } = resolveModel(catalog, key)!;
  const connection = connectAssistant({
    base,
    sessionId: "session",
    data,
    publish: () => {},
    refresh: async () => assert.fail(),
  });
  const tasks: string[] = [];
  t.mock.method(
    globalThis,
    "fetch",
    async (_url: string, options: RequestInit) => {
      const body = JSON.parse(String(options.body));
      tasks.push(body.task);
      assert.deepEqual(body, {
        provider: "Local",
        model: "3D",
        session_id: "session",
        task: "findings",
        ct_task: "detection",
        consent: true,
        offset: 0,
      });
      return Response.json({
        provider: "Local",
        model: "3D",
        total: 12,
        frames: Array.from({ length: 12 }, (_, i) => ({
          ...image(i + 1),
          findings: [],
        })),
      });
    },
  );
  assert.equal(connection.volume, true);
  assert.equal(connection.draft, undefined);
  const { signal } = new AbortController();
  assert.deepEqual(await connection.analyze!("report", signal), []);
  assert.deepEqual(tasks, ["findings"]);
});

test("a CT draft attaches four verified sources and retries only the missing context after renewal", async (t) => {
  const origin = "https://care.example.test";
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: { location: { origin }, localStorage: { getItem: () => null } },
  });
  t.after(() => Reflect.deleteProperty(globalThis, "window"));

  const volume = {
    provider: "Local",
    model: "3D",
    ct_task: "detection" as const,
    volume: true,
    findings: true,
    max_images: 128,
    can_review: false,
    can_draft: false,
  };
  const catalog = {
    ...assignment,
    total: 128,
    modality: "CT" as const,
    max_images: 8,
    ...notesAllowed,
    findings: false,
    alternatives: [volume],
  };
  const { data } = resolveModel(catalog, modelKey(volume))!;
  const frames = volumeFrames();
  let current: StudyProgress | undefined;
  let analyses = 0;
  let refreshes = 0;
  const attempted: string[] = [];
  const { signal } = new AbortController();
  const connect = (sessionId: string) =>
    connectAssistant({
      base,
      sessionId,
      data,
      current,
      publish(reportId, frames, files) {
        assert.equal(reportId, "report");
        current = { scope: "test-study", frames, files };
      },
      async refresh(reportId) {
        assert.equal(reportId, "report");
        refreshes++;
      },
    });

  t.mock.method(
    globalThis,
    "fetch",
    async (url: string, options: RequestInit) => {
      assert.equal(options.method, "POST");
      assert.equal(options.credentials, "include");
      assert.equal(options.signal, signal);
      if (!(options.body instanceof FormData)) {
        analyses++;
        assert.equal(url, origin + base + "imaging-ai/");
        assert.deepEqual(JSON.parse(String(options.body)), {
          provider: volume.provider,
          model: volume.model,
          session_id: "first",
          ct_task: "detection",
          task: "findings",
          consent: true,
          offset: 0,
        });
        return Response.json({
          provider: volume.provider,
          model: volume.model,
          total: 128,
          frames,
        });
      }
      assert.equal(url, origin + base + "key-images/");
      assert.equal(current?.frames.length, 128);
      const form = options.body;
      const uid = String(form.get("sop_uid"));
      const source = frames.find((frame) => frame.sop_uid === uid);
      assert.ok(source?.key_image);
      const number = source.key_image.number;
      assert.equal(form.get("report_id"), "report");
      assert.equal(form.get("series_uid"), "1.2.3");
      assert.equal(form.get("name"), "CareAI · CT · " + number);
      assert.equal(
        form.get("suggested_regions"),
        number === 88 ? JSON.stringify([suggestion.box]) : "[]",
      );
      assert.equal(form.has("image"), false);
      const session = form.get("session_id");
      attempted.push(session + "/" + uid);
      if (number === 91 && session === "first") {
        return Response.json({ detail: "Session expired" }, { status: 403 });
      }
      return Response.json({ id: "file-" + number, report_id: "report" });
    },
  );

  // A source outside the selected four belongs to this same CT. A bad
  // response must not enter the retry cache or create an attachment.
  const expectedSeries = frames[0].series_uid;
  frames[0].series_uid = "1.2.4";
  await assert.rejects(
    connect("first").analyze!("report", signal),
    /Invalid key image/,
  );
  assert.equal(Boolean(current), false);
  assert.equal(attempted.length, 0);
  frames[0].series_uid = expectedSeries;
  await assert.rejects(
    connect("first").analyze!("report", signal),
    /Session expired/,
  );
  assert.deepEqual(current?.files, {
    "1.2.3.44": "file-85",
    "1.2.3.42": "file-87",
    "1.2.3.41": "file-88",
  });
  assert.equal(refreshes, 1);
  const renewed = connect("renewed");
  assert.equal(renewed.reviewed, 128);
  const results = await renewed.analyze!("report", signal);
  assert.deepEqual(results, [
    {
      fileId: "file-85",
      findings: [],
      keyImage: { number: 85, total: 128, spacingMm: 2.5, offsetMm: -7.5 },
    },
    {
      fileId: "file-87",
      findings: [],
      keyImage: { number: 87, total: 128, spacingMm: 2.5, offsetMm: -2.5 },
    },
    {
      fileId: "file-88",
      findings: [suggestion.text],
      keyImage: { number: 88, total: 128, spacingMm: 2.5, offsetMm: 0 },
    },
    {
      fileId: "file-91",
      findings: [],
      keyImage: { number: 91, total: 128, spacingMm: 2.5, offsetMm: 7.5 },
    },
  ]);
  assert.equal(analyses, 2);
  assert.equal(refreshes, 2);
  assert.deepEqual(attempted, [
    "first/1.2.3.44",
    "first/1.2.3.42",
    "first/1.2.3.41",
    "first/1.2.3.38",
    "renewed/1.2.3.38",
  ]);
});

test("two local CT tasks route independently and only the mask target uploads its outline", async (t) => {
  const origin = "https://care.example.test";
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: { location: { origin }, localStorage: { getItem: () => null } },
  });
  t.after(() => Reflect.deleteProperty(globalThis, "window"));
  const detector = {
    provider: "Detector",
    model: "Nodules",
    volume: true,
    findings: true,
    max_images: 128,
    ct_task: "detection" as const,
    can_review: false,
    can_draft: false,
  };
  const segmenter = {
    ...detector,
    provider: "Segmenter",
    ct_task: "segmentation" as const,
  };
  const catalog = {
    ...assignment,
    modality: "CT" as const,
    total: 128,
    max_images: 8,
    ...notesAllowed,
    findings: false,
    alternatives: [detector, segmenter],
  };
  const segmentation = resolveModel(catalog, modelKey(segmenter))!;
  assert.equal(segmentation.choices.length, 3);
  assert.equal(segmentation.data.provider, "Segmenter");
  assert.equal(
    resolveModel({ ...catalog, alternatives: [detector] }, modelKey(segmenter)),
    undefined,
  );
  assert.equal(
    resolveModel({ ...catalog, modality: "MR" }, modelKey(segmenter)),
    undefined,
  );
  assert.equal(
    resolveModel(
      { ...catalog, alternatives: [{ ...segmenter, ct_task: "detection" }] },
      modelKey(segmenter),
    ),
    undefined,
  );
  const frames = volumeFrames();
  const target = frames[40];
  const polygon = [
    [450, 250],
    [530, 268],
    [500, 380],
  ];
  const uploads: FormData[] = [];
  let calls = 0;
  const signal = new AbortController().signal;
  function analyze(choice: typeof segmentation.data) {
    return connectAssistant({
      base,
      sessionId: "grant",
      data: choice,
      publish: () => {},
      refresh: async () => {},
    }).analyze!("demo", signal);
  }
  t.mock.method(globalThis, "fetch", async (_url: string, req: RequestInit) => {
    if (req.body instanceof FormData) {
      uploads.push(req.body);
      return Response.json({ id: "file" + uploads.length, report_id: "demo" });
    }
    const { provider, model, offset, ct_task } = JSON.parse(String(req.body));
    assert.equal(ct_task, calls === 0 ? "detection" : "segmentation");
    assert.equal(offset, 0);
    assert.equal(
      provider,
      calls++ === 0 ? detector.provider : segmenter.provider,
    );
    return Response.json({ provider, model, total: 128, frames });
  });
  const show = (contour: number[][]) => {
    target.findings = [{ ...suggestion, contour }];
  };
  show(polygon);
  await assert.rejects(
    analyze(resolveModel(catalog, modelKey(detector))!.data),
    /Invalid finding/,
  );
  for (const shape of [
    [],
    polygon.slice(0, 2),
    [...polygon, polygon[0]],
    [[250, 450], ...polygon],
    [
      [450, 250],
      [461, 250],
      [470, 250],
    ],
  ]) {
    show(shape);
    await assert.rejects(analyze(segmentation.data), /Invalid finding/);
  }
  assert.equal(uploads.length, 0);
  show(polygon);
  const result = await analyze(segmentation.data);
  assert.equal(result.length, 4);
  assert.deepEqual(
    uploads.map((form) => form.get("suggested_contour")),
    [null, null, JSON.stringify(polygon), null],
  );
  assert.equal(uploads[2].get("sop_uid"), target.sop_uid);
});

test("one click binds the local report task, keeps model conclusions on the target and never switches providers", async (t) => {
  const origin = "https://care.example.test";
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: { location: { origin }, localStorage: { getItem: () => null } },
  });
  t.after(() => Reflect.deleteProperty(globalThis, "window"));
  const combo = {
    provider: "Combined local",
    model: "Nodule report",
    findings: true,
    max_images: 128,
    volume: true,
    ct_task: "nodule_report" as const,
    can_review: false,
    can_draft: false,
  };
  const other = { ...combo, model: "Other" };
  const catalog = {
    ...assignment,
    modality: "CT" as const,
    total: 128,
    max_images: 8,
    ...notesAllowed,
    findings: false,
    alternatives: [combo],
  };
  const { data } = resolveModel(catalog, modelKey(combo))!;
  assert.equal(data.provider, combo.provider);
  assert.equal(resolveModel(catalog)?.data.provider, assignment.provider);
  assert.equal(
    resolveModel(catalog, modelKey(catalog))!.data.provider,
    assignment.provider,
  );
  assert.equal(
    resolveModel({ ...catalog, alternatives: [combo, other] })!.data.provider,
    assignment.provider,
  );
  assert.equal(
    resolveModel({ ...catalog, alternatives: [other] }, modelKey(combo)),
    undefined,
  );
  const frames = volumeFrames();
  const target = frames.find((f) => f.key_image?.role === "target")!;
  const contour = [
    [450, 250],
    [530, 268],
    [500, 380],
  ];
  const signal = new AbortController().signal;
  const requests: string[] = [];
  const uploaded: FormData[] = [];
  const connection = connectAssistant({
    base,
    sessionId: "grant",
    data,
    publish: () => {},
    refresh: async () => {},
  });
  t.mock.method(globalThis, "fetch", async (_url: string, req: RequestInit) => {
    if (req.body instanceof FormData) {
      uploaded.push(req.body);
      return Response.json({ id: "file" + uploaded.length, report_id: "demo" });
    }
    const payload = JSON.parse(String(req.body));
    assert.deepEqual(payload, {
      session_id: "grant",
      provider: combo.provider,
      model: combo.model,
      ct_task: "nodule_report",
      consent: true,
      task: "findings",
      offset: 0,
    });
    requests.push(payload.ct_task);
    return Response.json({
      provider: combo.provider,
      model: combo.model,
      total: 128,
      frames,
    });
  });
  for (const impression of [undefined, "", "Wrong\nheading", "a".repeat(301)]) {
    target.findings = [{ ...suggestion, contour, impression }];
    await assert.rejects(
      connection.analyze!("demo", signal),
      /Invalid finding/,
    );
  }
  assert.equal(uploaded.length, 0);
  requests.length = 0;
  target.findings = [
    { ...suggestion, contour, impression: "Possible candidate." },
  ];
  const result = await connection.analyze!("demo", signal);
  assert.deepEqual(requests, ["nodule_report"]);
  assert.deepEqual(
    result.map((s) => s.impression),
    [undefined, undefined, "Possible candidate.", undefined],
  );
  assert.equal(uploaded.length, 4);
  assert.equal(uploaded[2].get("suggested_contour"), JSON.stringify(contour));
});
