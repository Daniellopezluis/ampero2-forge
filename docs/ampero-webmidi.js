/**
 * ampero-webmidi.js — Pure-JS WebMIDI + LZO1X + TLV Stage Client for Hotone Ampero II
 * Part of ampero2-forge (MIT License)
 */

const HEADER = [0xF0, 0x21, 0x25, 0x4D, 0x50, 0x00, 0x00];
const CHUNK_SIZE = 185;
const EMPTY_ALG = 0xFFFFFFFF;

export const CMD = {
  CONNECT: 0x05000017,
  CURRENT_PRESET: 0x00090000,
  PRESET_DUMP: 0x01000000,
  PRESET_LIST: 0x01080000,
  CURRENT_SCENE: 0x03000001,
  PRESET_CHANGED: 0x03000003,
  FIRMWARE: 0x03000005,
  USER_IR_NAMES: 0x04000003,
  NAM_NAMES: 0x08000003,
};

export const MODULE_NAMES = {
  0: "DYN", 1: "FREQ", 2: "WAH", 3: "DRV", 4: "AMP", 5: "PRE",
  6: "CAB", 7: "IR", 8: "EQ", 9: "MOD", 10: "DLY", 11: "RVB",
  12: "VOL", 13: "CLONE", 14: "NAM", 15: "FX",
};

// ---------------------------------------------------------------------------
// Pure-JS LZO1X Decompressor (bit-exact with miniLZO 2.10) & Literal Compressor
// ---------------------------------------------------------------------------

export function lzo1xDecompress(src) {
  const n = src.length;
  const out = [];
  let ip = 0;

  const ext = (t, base) => {
    while (src[ip] === 0) {
      t += 255;
      ip++;
    }
    t += base + src[ip++];
    return t;
  };

  const lits = (k) => {
    if (ip + k > n) throw new Error("LZO input overrun");
    for (let i = 0; i < k; i++) out.push(src[ip++]);
  };

  const copy = (mpos, k) => {
    if (mpos < 0) throw new Error("LZO lookbehind overrun");
    for (let i = 0; i < k; i++) out.push(out[mpos + i]);
  };

  let state = "loop";
  let t = 0;

  if (src[0] > 17) {
    t = src[0] - 17;
    ip = 1;
    if (t < 4) {
      state = "match_next";
    } else {
      lits(t);
      state = "first_literal_run";
    }
  }

  while (ip < n) {
    if (state === "loop") {
      t = src[ip++];
      if (t >= 16) {
        state = "match";
        continue;
      }
      if (t === 0) t = ext(0, 15);
      lits(t + 3);
      state = "first_literal_run";
      continue;
    }
    if (state === "first_literal_run") {
      t = src[ip++];
      if (t >= 16) {
        state = "match";
        continue;
      }
      const mpos = out.length - 0x801 - (t >> 2) - (src[ip++] << 2);
      copy(mpos, 3);
      state = "match_done";
      continue;
    }
    if (state === "match") {
      if (t >= 64) {
        const mpos = out.length - 1 - ((t >> 2) & 7) - (src[ip++] << 3);
        copy(mpos, (t >> 5) + 1);
      } else if (t >= 32) {
        t &= 31;
        if (t === 0) t = ext(0, 31);
        const mpos = out.length - 1 - ((src[ip] | (src[ip + 1] << 8)) >> 2);
        ip += 2;
        copy(mpos, t + 2);
      } else if (t >= 16) {
        let mpos = out.length - ((t & 8) << 11);
        t &= 7;
        if (t === 0) t = ext(0, 7);
        mpos -= (src[ip] | (src[ip + 1] << 8)) >> 2;
        ip += 2;
        if (mpos === out.length) break; // EOF marker (11 00 00)
        mpos -= 0x4000;
        copy(mpos, t + 2);
      } else {
        const mpos = out.length - 1 - (t >> 2) - (src[ip++] << 2);
        copy(mpos, 2);
      }
      state = "match_done";
      continue;
    }
    if (state === "match_done") {
      t = src[ip - 2] & 3;
      state = t === 0 ? "loop" : "match_next";
      continue;
    }
    if (state === "match_next") {
      lits(t);
      t = src[ip++];
      state = "match";
      continue;
    }
  }
  return new Uint8Array(out);
}

/** Valid LZO1X literal-only encoder for short command payloads. */
export function lzo1xCompress(src) {
  if (!src || src.length === 0) return new Uint8Array(0);
  const out = [];
  const k = src.length;
  if (k <= 238) {
    out.push(17 + k);
  } else {
    out.push(0);
    let rem = k - 18;
    while (rem > 255) {
      out.push(0);
      rem -= 255;
    }
    out.push(rem);
  }
  for (let i = 0; i < k; i++) out.push(src[i]);
  out.push(0x11, 0x00, 0x00); // EOF
  return new Uint8Array(out);
}

// ---------------------------------------------------------------------------
// SysEx Framing & Helpers
// ---------------------------------------------------------------------------

export function indexToSlotLabel(index, slotsPerBank = 4) {
  const bank = Math.floor(index / slotsPerBank) + 1;
  const slot = (index % slotsPerBank) + 1;
  return `A${String(bank).padStart(2, "0")}-${slot}`;
}

function decodeCStr(bytes) {
  let end = bytes.length;
  for (let i = 0; i < bytes.length; i++) {
    if (bytes[i] === 0x00 || bytes[i] === 0xFF) {
      end = i;
      break;
    }
  }
  return new TextDecoder("utf-8").decode(bytes.subarray(0, end)).trim();
}

export function encodeSysEx(cmd, payload = new Uint8Array(0), kind = 0x11) {
  const lzo = payload.length > 0 ? lzo1xCompress(payload) : new Uint8Array(0);
  const stream = new Uint8Array(8 + lzo.length);
  const dv = new DataView(stream.buffer);
  dv.setUint32(0, cmd, true);
  dv.setUint32(4, lzo.length, true);
  stream.set(lzo, 8);

  const total = stream.length;
  const frames = [];
  for (let off = 0; off < Math.max(total, 1); off += CHUNK_SIZE) {
    const chunk = stream.subarray(off, off + CHUNK_SIZE);
    const nibbles = new Uint8Array(chunk.length * 2);
    let cs = 0;
    for (let i = 0; i < chunk.length; i++) {
      const hi = chunk[i] >> 4;
      const lo = chunk[i] & 0x0F;
      nibbles[i * 2] = hi;
      nibbles[i * 2 + 1] = lo;
      cs = (cs + hi + lo) & 0x7F;
    }
    const frame = new Uint8Array(HEADER.length + 6 + nibbles.length + 1);
    frame.set(HEADER, 0);
    frame[7] = cs;
    frame[8] = kind;
    frame[9] = total & 0x7F;
    frame[10] = (total >> 7) & 0x7F;
    frame[11] = off & 0x7F;
    frame[12] = (off >> 7) & 0x7F;
    frame.set(nibbles, 13);
    frame[frame.length - 1] = 0xF7;
    frames.push(frame);
  }
  return frames;
}

function parseFrame(data) {
  if (data.length < 14 || data[data.length - 1] !== 0xF7) return null;
  for (let i = 0; i < HEADER.length; i++) {
    if (data[i] !== HEADER[i]) return null;
  }
  const total = data[9] | (data[10] << 7);
  const offset = data[11] | (data[12] << 7);
  const nibLen = data.length - 14;
  const out = new Uint8Array(Math.floor(nibLen / 2));
  for (let i = 0; i < out.length; i++) {
    out[i] = (data[13 + i * 2] << 4) | data[13 + i * 2 + 1];
  }
  return { kind: data[8], total, offset, data: out };
}

class FrameAssembler {
  constructor() {
    this.total = null;
    this.chunks = new Map();
    this.received = 0;
  }

  feed(raw) {
    const f = parseFrame(raw);
    if (!f) return null;
    if (f.offset === 0 || this.total !== f.total) {
      this.total = f.total;
      this.chunks.clear();
      this.received = 0;
    }
    if (!this.chunks.has(f.offset)) {
      this.chunks.set(f.offset, f.data);
      this.received += f.data.length;
    }
    if (this.received < this.total) return null;

    const full = new Uint8Array(this.total);
    for (const [off, buf] of this.chunks.entries()) {
      full.set(buf, off);
    }
    this.total = null;
    this.chunks.clear();
    this.received = 0;

    if (full.length < 8) return null;
    const dv = new DataView(full.buffer, full.byteOffset, full.byteLength);
    const cmd = dv.getUint32(0, true);
    const lzoLen = dv.getUint32(4, true);
    const lzoData = full.subarray(8, 8 + lzoLen);
    const payload = lzoLen > 0 ? lzo1xDecompress(lzoData) : new Uint8Array(0);
    return { cmd, kind: f.kind, payload };
  }
}

// ---------------------------------------------------------------------------
// TLV Preset Decoder (Scenes, Block Modules & Live Enabled States)
// ---------------------------------------------------------------------------

export function decodePresetTLV(raw, namNames = {}, irNames = {}) {
  const tags = new Map();
  const dv = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  let pos = 0;
  while (pos + 8 <= raw.length) {
    const tag = dv.getUint32(pos, true);
    const len = dv.getUint32(pos + 4, true);
    pos += 8;
    tags.set(tag, raw.subarray(pos, pos + len));
    pos += len;
  }

  const t0 = tags.get(0);
  const t1 = tags.get(1);
  const t4 = tags.get(4);
  const t5 = tags.get(5);
  if (!t0 || !t1 || !t4 || !t5) return null;

  const nScenes = t0[0];
  const nSlots = t0[2];
  const name = decodeCStr(t1.subarray(4, 21));

  // Tag 4: order[12], mod[12], alg[12] (u32 LE)
  const order = Array.from(t4.subarray(0, 12));
  const mods = Array.from(t4.subarray(12, 24));
  const t4dv = new DataView(t4.buffer, t4.byteOffset, t4.byteLength);
  const algs = [];
  for (let s = 0; s < 12; s++) algs.push(t4dv.getUint32(24 + s * 4, true));

  // Tag 5: params (nScenes * 12 * 25 * 4), enabled (nScenes * 12), vol (nScenes * 2), tempo (nScenes * 2), ..., names (nScenes * 8 at end)
  const paramsBytes = nScenes * nSlots * 25 * 4;
  const enabledOff = paramsBytes;
  const namesOff = t5.length - nScenes * 8;

  const scenes = [];
  for (let sc = 0; sc < nScenes; sc++) {
    const scName = decodeCStr(t5.subarray(namesOff + sc * 8, namesOff + (sc + 1) * 8)) || `Scene ${sc + 1}`;
    const enabled = [];
    for (let s = 0; s < 12; s++) {
      enabled.push(t5[enabledOff + sc * 12 + s] !== 0);
    }
    scenes.push({ index: sc, name: scName, enabled });
  }

  const blocks = [];
  for (let chainPos = 0; chainPos < 12; chainPos++) {
    const slot = order[chainPos];
    const alg = algs[slot];
    if (alg === EMPTY_ALG) continue;
    const modIdx = mods[slot];
    const modName = MODULE_NAMES[modIdx] || `M${modIdx}`;
    let label = modName;
    if (alg >= 0x10000000 && alg <= 0x1000001D) {
      const nSlot = (alg - 0x10000000) + 1;
      label = namNames[nSlot] ? `NAM: ${namNames[nSlot]}` : `NAM #${nSlot}`;
    } else if (alg >= 0x0A100000 && alg <= 0x0A1000FF) {
      const iSlot = (alg - 0x0A100000) + 1;
      label = irNames[iSlot] ? `IR: ${irNames[iSlot]}` : `IR #${iSlot}`;
    }
    blocks.push({ chainPos, slot, chain: chainPos < 6 ? "A" : "B", module: modName, alg, label });
  }

  return { name, nScenes, scenes, blocks };
}

// ---------------------------------------------------------------------------
// Ampero II WebMIDI Live Stage Client
// ---------------------------------------------------------------------------

export class AmperoWebMIDI {
  constructor(callbacks = {}) {
    this.cb = callbacks;
    this.midi = null;
    this.input = null;
    this.output = null;
    this.assembler = new FrameAssembler();
    this.waiters = [];
    this.connected = false;
    this.firmware = "";
    this.presets = [];
    this.namNames = {};
    this.irNames = {};
    this.currentPresetIdx = 0;
    this.currentSceneIdx = 0;
    this.currentPresetDetail = null;
    this.pollTimer = null;
    this.polling = false;
  }

  async init() {
    if (!navigator.requestMIDIAccess) {
      this.cb.onStatus?.("error", "WebMIDI not supported in this browser (use Chrome on Android/Desktop).");
      return false;
    }
    try {
      this.midi = await navigator.requestMIDIAccess({ sysex: true });
    } catch (err) {
      this.cb.onStatus?.("error", `MIDI permission denied: ${err.message}`);
      return false;
    }

    this.midi.onstatechange = () => this._handlePortChange();
    return await this._tryConnect();
  }

  async _handlePortChange() {
    if (!this.connected) {
      await this._tryConnect();
    } else if (this.input?.state === "disconnected" || this.output?.state === "disconnected") {
      this.disconnect();
      this.cb.onStatus?.("waiting", "Ampero II disconnected — plug USB-C back in...");
    }
  }

  _findPorts() {
    let inp = null;
    let out = null;
    for (const p of this.midi.inputs.values()) {
      if (/ampero|hotone/i.test(p.name || "")) { inp = p; break; }
    }
    for (const p of this.midi.outputs.values()) {
      if (/ampero|hotone/i.test(p.name || "")) { out = p; break; }
    }
    return { inp, out };
  }

  async _tryConnect() {
    const { inp, out } = this._findPorts();
    if (!inp || !out) {
      this.cb.onStatus?.("waiting", "Waiting for Ampero II over USB-C...");
      return false;
    }

    this.input = inp;
    this.output = out;
    try { await this.input.open(); } catch {}
    try { await this.output.open(); } catch {}
    this.assembler = new FrameAssembler();
    this.input.onmidimessage = (e) => this._onMidiMessage(e.data);
    this.connected = true;
    this.cb.onStatus?.("syncing", `Found ${inp.name} — syncing board...`);

    try {
      this._send(CMD.CONNECT, new Uint8Array(0), 0x12);
      await this._sleep(120);

      // Firmware
      const fwPayload = await this._request(CMD.FIRMWARE, new Uint8Array(0), CMD.FIRMWARE, 0x11, 2500).catch(() => null);
      if (fwPayload) this.firmware = decodeCStr(fwPayload);

      // NAM & User IR names (for human-readable chain labels)
      const namP = await this._request(CMD.NAM_NAMES, new Uint8Array(0), CMD.NAM_NAMES, 0x11, 2500).catch(() => null);
      if (namP) {
        this.namNames = {};
        for (let i = 0; i < 30 && (i + 1) * 17 <= namP.length; i++) {
          const nm = decodeCStr(namP.subarray(i * 17, (i + 1) * 17));
          if (nm) this.namNames[i + 1] = nm;
        }
      }
      const irP = await this._request(CMD.USER_IR_NAMES, new Uint8Array(0), CMD.USER_IR_NAMES, 0x11, 2500).catch(() => null);
      if (irP) {
        this.irNames = {};
        for (let i = 0; (i + 1) * 32 <= irP.length; i++) {
          const nm = decodeCStr(irP.subarray(i * 32, (i + 1) * 32));
          if (nm) this.irNames[i + 1] = nm;
        }
      }

      // Current preset + scene + live detail first (to auto-detect Stomp=3 / Ampero II=4 / Stage=5 slots/bank)
      await this.refreshCurrentState();
      const nSc = this.currentPresetDetail?.nScenes;
      const slotsPerBank = (nSc >= 3 && nSc <= 5) ? nSc : 4;
      const modelLabel = slotsPerBank === 3 ? "AMPERO II STOMP" : slotsPerBank === 5 ? "AMPERO II STAGE" : "AMPERO II";

      // Full preset list: u16 order[300] (600 B), char name[300][17] (5100 B)
      const listP = await this._request(CMD.PRESET_LIST, new Uint8Array(0), CMD.PRESET_LIST, 0x11, 5000);
      this.presets = [];
      const NAME_OFFSET = 600;
      const MAX_PRESETS = 300;
      for (let idx = 0; idx < MAX_PRESETS && NAME_OFFSET + (idx + 1) * 17 <= listP.length; idx++) {
        const name = decodeCStr(listP.subarray(NAME_OFFSET + idx * 17, NAME_OFFSET + (idx + 1) * 17));
        this.presets.push({ index: idx, slot: indexToSlotLabel(idx, slotsPerBank), name: name || "Empty" });
      }

      this.cb.onStatus?.("online", `ONLINE // ${modelLabel} ${this.firmware || "USB"}`);
      this.cb.onSync?.(this.getSnapshot());
      this._startPolling();
      return true;
    } catch (err) {
      this.cb.onStatus?.("error", `Sync failed: ${err.message}`);
      return false;
    }
  }

  async disconnect() {
    if (this.pollTimer) clearInterval(this.pollTimer);
    this.pollTimer = null;
    this.polling = false;
    for (const w of this.waiters) {
      clearTimeout(w.timer);
    }
    this.waiters = [];
    this.assembler = new FrameAssembler();
    if (this.input) {
      this.input.onmidimessage = null;
      try { await this.input.close(); } catch {}
    }
    if (this.output) {
      try { await this.output.close(); } catch {}
    }
    this.input = null;
    this.output = null;
    this.connected = false;
  }

  async reconnect() {
    this.cb.onStatus?.("syncing", "RECONNECTING // RESETTING USB-MIDI...");
    await this.disconnect();
    await this._sleep(180);
    return await this.init();
  }

  _startPolling() {
    if (this.pollTimer) clearInterval(this.pollTimer);
    // Lightweight fallback poll so external footswitch stomps always stay in sync
    this.pollTimer = setInterval(async () => {
      if (!this.connected || this.polling) return;
      this.polling = true;
      try {
        const pCur = await this._request(CMD.CURRENT_PRESET, new Uint8Array(0), CMD.CURRENT_PRESET, 0x11, 1200);
        const newIdx = new DataView(pCur.buffer, pCur.byteOffset, pCur.byteLength).getUint32(0, true);
        const sCur = await this._request(CMD.CURRENT_SCENE, new Uint8Array(0), CMD.CURRENT_SCENE, 0x11, 1200);
        const newSc = sCur.length > 0 ? sCur[0] : 0;

        if (newIdx !== this.currentPresetIdx) {
          this.currentPresetIdx = newIdx;
          this.currentSceneIdx = newSc;
          await this._fetchPresetDetail(newIdx);
          this.cb.onSync?.(this.getSnapshot());
        } else if (newSc !== this.currentSceneIdx) {
          this.currentSceneIdx = newSc;
          this.cb.onSync?.(this.getSnapshot());
        }
      } catch {
        // Ignore transient timeouts during fast stomping
      } finally {
        this.polling = false;
      }
    }, 650);
  }

  async refreshCurrentState() {
    const pCur = await this._request(CMD.CURRENT_PRESET, new Uint8Array(0), CMD.CURRENT_PRESET, 0x11, 2500);
    this.currentPresetIdx = new DataView(pCur.buffer, pCur.byteOffset, pCur.byteLength).getUint32(0, true);
    const sCur = await this._request(CMD.CURRENT_SCENE, new Uint8Array(0), CMD.CURRENT_SCENE, 0x11, 2500);
    this.currentSceneIdx = sCur.length > 0 ? sCur[0] : 0;
    await this._fetchPresetDetail(this.currentPresetIdx);
  }

  async _fetchPresetDetail(idx) {
    const buf = new Uint8Array(4);
    new DataView(buf.buffer).setUint32(0, idx, true);
    const resp = await this._request(CMD.PRESET_DUMP, buf, CMD.PRESET_DUMP, 0x11, 4000);
    const tlv = resp.subarray(4);
    this.currentPresetDetail = decodePresetTLV(tlv, this.namNames, this.irNames);
  }

  async selectPreset(idx) {
    if (!this.connected) return;
    const buf = new Uint8Array(4);
    new DataView(buf.buffer).setUint32(0, idx, true);
    this._send(CMD.CURRENT_PRESET, buf, 0x12);
    this.currentPresetIdx = idx;
    this.currentSceneIdx = 0;
    await this._sleep(140);
    await this._fetchPresetDetail(idx).catch(() => {});
    this.cb.onSync?.(this.getSnapshot());
  }

  async selectScene(sc) {
    if (!this.connected) return;
    this._send(CMD.CURRENT_SCENE, new Uint8Array([sc & 0xFF]), 0x12);
    this.currentSceneIdx = sc;
    this.cb.onSync?.(this.getSnapshot());
  }

  getSnapshot() {
    return {
      connected: this.connected,
      firmware: this.firmware,
      presets: this.presets,
      currentPresetIdx: this.currentPresetIdx,
      currentSceneIdx: this.currentSceneIdx,
      detail: this.currentPresetDetail,
    };
  }

  _send(cmd, payload, kind = 0x11) {
    if (!this.output) return;
    const frames = encodeSysEx(cmd, payload, kind);
    for (const f of frames) this.output.send(f);
  }

  _request(cmd, payload, expectCmd, kind = 0x11, timeoutMs = 3000) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.waiters = this.waiters.filter((w) => w !== waiter);
        reject(new Error(`Timeout waiting for 0x${expectCmd.toString(16)}`));
      }, timeoutMs);
      const waiter = { expectCmd, resolve, timer };
      this.waiters.push(waiter);
      this._send(cmd, payload, kind);
    });
  }

  _onMidiMessage(data) {
    const msg = this.assembler.feed(data);
    if (!msg) return;

    // Resolve any pending request waiter first
    const idx = this.waiters.findIndex((w) => w.expectCmd === msg.cmd);
    if (idx !== -1) {
      const [w] = this.waiters.splice(idx, 1);
      clearTimeout(w.timer);
      w.resolve(msg.payload);
      return;
    }

    // Unsolicited live push notifications from the hardware!
    if (msg.cmd === CMD.CURRENT_PRESET && msg.payload.length >= 4) {
      const newIdx = new DataView(msg.payload.buffer, msg.payload.byteOffset, msg.payload.byteLength).getUint32(0, true);
      if (newIdx !== this.currentPresetIdx) {
        this.currentPresetIdx = newIdx;
        this._fetchPresetDetail(newIdx).then(() => this.cb.onSync?.(this.getSnapshot())).catch(() => {});
      }
    } else if (msg.cmd === CMD.CURRENT_SCENE && msg.payload.length >= 1) {
      const newSc = msg.payload[0];
      if (newSc !== this.currentSceneIdx) {
        this.currentSceneIdx = newSc;
        this.cb.onSync?.(this.getSnapshot());
      }
    }
  }

  _sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }
}
