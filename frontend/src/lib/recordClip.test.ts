import { expect, it } from "vitest";
import { encodeWav, waveformPeaks } from "./recordClip";

it("shows silence, negative peaks and a partial final waveform bin", () => {
  const input = new Float32Array(1025);
  input[512] = -0.25;
  input[1024] = 1;
  expect(waveformPeaks(input)).toEqual([0, 0.5, 1]);
});

it("caps recorded PCM exactly at two minutes, including a partial final buffer", async () => {
  const blob = encodeWav(new Float32Array(16000 * 120 + 1024), 16000);
  expect(blob.size).toBe(44 + 16000 * 120 * 2);
  expect(blob.type).toBe("audio/wav");
});
