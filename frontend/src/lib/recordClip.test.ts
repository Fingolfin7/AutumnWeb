import { expect, it } from "vitest";
import { encodeWav } from "./recordClip";

it("caps recorded PCM exactly at two minutes, including a partial final buffer", async () => {
  const blob = encodeWav(new Float32Array(16000 * 120 + 1024), 16000);
  expect(blob.size).toBe(44 + 16000 * 120 * 2);
  expect(blob.type).toBe("audio/wav");
});
