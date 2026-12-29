// Keep the recorder and server on the same integer sample boundary.
export function encodeWav(samples: Float32Array, rate: number) {
  const count = Math.min(samples.length, rate * 120);
  const buffer = new ArrayBuffer(44 + count * 2);
  const view = new DataView(buffer);
  const string = (offset: number, s: string) => [...s].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  string(0, "RIFF");
  view.setUint32(4, buffer.byteLength - 8, true);
  string(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  string(36, "data");
  view.setUint32(40, count * 2, true);
  for (let i = 0; i < count; i++) view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, samples[i]!)) * 32767, true);
  return new Blob([buffer], { type: "audio/wav" });
}

// A 32 ms envelope from the exact PCM being saved. Silence stays flat.
export function waveformPeaks(input: Float32Array) {
  const peaks: number[] = [];
  for (let start = 0; start < input.length; start += 512) {
    let peak = 0;
    for (let i = start; i < Math.min(start + 512, input.length); i++) {
      peak = Math.max(peak, Math.abs(input[i]!));
    }
    peaks.push(Math.min(1, Math.sqrt(peak)));
  }
  return peaks;
}

export async function recordClip(
  tick: (seconds: number) => void,
  finish: (clip: Blob | null) => void,
  showPeaks: (peaks: number[]) => void,
) {
  const context = new AudioContext({ sampleRate: 16000 });
  let stream: MediaStream | undefined;
  function release() {
    stream?.getTracks().forEach(track => track.stop());
    void context.close();
  }
  try {
    await context.resume();
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const source = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(2048, 1, 1);
    const samples = new Float32Array(120 * context.sampleRate);
    let offset = 0;
    const end = performance.now() + 120000;
    const timer = window.setInterval(() => {
      const remaining = Math.ceil((end - performance.now()) / 1000);
      if (remaining <= 0) stop();
      else tick(remaining);
    }, 200);
    let done = false;
    function stop() {
      if (done) return;
      done = true;
      clearInterval(timer);
      processor.disconnect();
      source.disconnect();
      release();
      finish(offset ? encodeWav(samples.subarray(0, offset), context.sampleRate) : null);
    }
    processor.onaudioprocess = event => {
      if (done) return;
      const input = event.inputBuffer.getChannelData(0).subarray(0, samples.length - offset);
      samples.set(input, offset);
      offset += input.length;
      showPeaks(waveformPeaks(input));
      if (offset >= samples.length) stop();
    };
    stream.getAudioTracks()[0]!.onended = stop;
    source.connect(processor);
    processor.connect(context.destination);
    tick(120);
    return stop;
  } catch (error) {
    release();
    throw error;
  }
}
