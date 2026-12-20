import assert from "node:assert/strict";
import test from "node:test";
import { eligibleReports, isCurrentCapture } from "../src/api/keyImage";

test("only this order's preliminary reports are destinations", () => {
  const make = (id: string, status: string, order: string) => ({
    id,
    status,
    service_request: { id: order },
  });
  const draft = make("one", "preliminary", "a");
  const second = make("two", "preliminary", "a");
  assert.deepEqual(
    eligibleReports(
      [
        draft,
        make("three", "final", "a"),
        make("four", "preliminary", "b"),
        second,
        { id: "five", status: "preliminary" },
      ],
      "a",
    ),
    [draft, second],
  );
});

test("reject captures from a different source, expired grant identity or malformed payload", () => {
  const origin = "https://care.example.test";
  const frame = {} as Window;
  const data = {
    type: "care-imaging:key-image",
    studyId: "ct",
    sessionId: "current",
    seriesUID: "1.2",
    sopUID: "1.2.3",
    seriesNumber: 1,
    imageNumber: 33,
    image: new File(["..."], "test.png", { type: "image/png" }),
  };
  const valid = (
    overrides: Record<string, unknown>,
    source = frame,
    sender = origin,
  ) =>
    isCurrentCapture(
      {
        data: { ...data, ...overrides },
        origin: sender,
        source,
      } as MessageEvent,
      origin,
      frame,
      "current",
      "ct",
    );
  assert.equal(valid({}), true);
  assert.equal(valid({}, {} as Window), false);
  assert.equal(valid({}, frame, "https://invalid.example.test"), false);
  for (const payload of [
    { studyId: "another" },
    { sessionId: "old" },
    { sopUID: "../" },
    { type: "unknown" },
    { imageNumber: 0 },
    { image: null },
    { image: new File(["a"], "a.svg", { type: "image/svg+xml" }) },
  ]) {
    assert.equal(valid(payload), false);
  }
});
