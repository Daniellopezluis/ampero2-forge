package com.ampero2forge.stage

import java.nio.ByteBuffer
import java.nio.ByteOrder

data class PresetEntry(
    val index: Int,
    val slot: String,
    val name: String,
)

data class SceneInfo(
    val index: Int,
    val name: String,
)

data class PresetDetail(
    val name: String,
    val nScenes: Int,
    val scenes: List<SceneInfo>,
)

data class SysExMessage(
    val cmd: Int,
    val kind: Int,
    val payload: ByteArray,
)

object AmperoProtocol {
    private val HEADER = byteArrayOf(
        0xF0.toByte(), 0x21, 0x25, 0x4D, 0x50, 0x00, 0x00
    )
    private const val CHUNK_SIZE = 185

    const val CMD_CONNECT = 0x05000017
    const val CMD_CURRENT_PRESET = 0x00090000
    const val CMD_PRESET_DUMP = 0x01000000
    const val CMD_PRESET_LIST = 0x01080000
    const val CMD_CURRENT_SCENE = 0x03000001
    const val CMD_FIRMWARE = 0x03000005

    fun indexToSlotLabel(index: Int, slotsPerBank: Int = 4): String {
        val bank = (index / slotsPerBank) + 1
        val slot = (index % slotsPerBank) + 1
        return "A%02d-%d".format(bank, slot)
    }

    fun decodeCStr(bytes: ByteArray, offset: Int = 0, length: Int = bytes.size - offset): String {
        var end = offset + length
        for (i in offset until (offset + length)) {
            val b = bytes[i].toInt() and 0xFF
            if (b == 0x00 || b == 0xFF) {
                end = i
                break
            }
        }
        return String(bytes, offset, (end - offset).coerceAtLeast(0), Charsets.UTF_8).trim()
    }

    fun u32le(v: Int): ByteArray =
        ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(v).array()

    fun readU32le(bytes: ByteArray, offset: Int = 0): Int =
        ByteBuffer.wrap(bytes, offset, 4).order(ByteOrder.LITTLE_ENDIAN).int

    fun encodeSysEx(cmd: Int, payload: ByteArray = ByteArray(0), kind: Int = 0x11): List<ByteArray> {
        val lzo = if (payload.isNotEmpty()) Lzo1x.compressLiteral(payload) else ByteArray(0)
        val stream = ByteArray(8 + lzo.size)
        ByteBuffer.wrap(stream).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(cmd)
            .putInt(lzo.size)
        System.arraycopy(lzo, 0, stream, 8, lzo.size)

        val total = stream.size
        val frames = ArrayList<ByteArray>()
        var off = 0
        while (off < maxOf(total, 1)) {
            val end = minOf(off + CHUNK_SIZE, total)
            val chunkLen = end - off
            val nibbles = ByteArray(chunkLen * 2)
            var cs = 0
            for (i in 0 until chunkLen) {
                val b = stream[off + i].toInt() and 0xFF
                val hi = b ushr 4
                val lo = b and 0x0F
                nibbles[i * 2] = hi.toByte()
                nibbles[i * 2 + 1] = lo.toByte()
                cs = (cs + hi + lo) and 0x7F
            }
            val frame = ByteArray(HEADER.size + 6 + nibbles.size + 1)
            System.arraycopy(HEADER, 0, frame, 0, HEADER.size)
            frame[7] = cs.toByte()
            frame[8] = kind.toByte()
            frame[9] = (total and 0x7F).toByte()
            frame[10] = ((total ushr 7) and 0x7F).toByte()
            frame[11] = (off and 0x7F).toByte()
            frame[12] = ((off ushr 7) and 0x7F).toByte()
            System.arraycopy(nibbles, 0, frame, 13, nibbles.size)
            frame[frame.size - 1] = 0xF7.toByte()
            frames.add(frame)
            off += CHUNK_SIZE
        }
        return frames
    }

    /** Parse 0x01080000 preset list: u16 order[300] (600 B) + char name[300][17] (5100 B). */
    fun decodePresetList(payload: ByteArray, slotsPerBank: Int = 4): List<PresetEntry> {
        val nameOffset = 600
        val out = ArrayList<PresetEntry>(300)
        for (idx in 0 until 300) {
            val start = nameOffset + idx * 17
            if (start + 17 > payload.size) break
            val name = decodeCStr(payload, start, 17).ifEmpty { "Empty" }
            out.add(PresetEntry(index = idx, slot = indexToSlotLabel(idx, slotsPerBank), name = name))
        }
        return out
    }

    /** Decode preset TLV (after 4-byte index header) to extract name & scene names. */
    fun decodePresetTLV(raw: ByteArray): PresetDetail? {
        val tags = HashMap<Int, ByteArray>()
        var pos = 0
        while (pos + 8 <= raw.size) {
            val tag = readU32le(raw, pos)
            val len = readU32le(raw, pos + 4)
            pos += 8
            if (len < 0 || pos + len > raw.size) break
            tags[tag] = raw.copyOfRange(pos, pos + len)
            pos += len
        }
        val t0 = tags[0] ?: return null
        val t1 = tags[1] ?: return null
        val t5 = tags[5] ?: return null

        val nScenes = (t0[0].toInt() and 0xFF).coerceIn(1, 8)
        val name = decodeCStr(t1, 4, 17)
        val namesOff = t5.size - nScenes * 8
        val scenes = (0 until nScenes).map { sc ->
            val scName = if (namesOff + (sc + 1) * 8 <= t5.size) {
                decodeCStr(t5, namesOff + sc * 8, 8).ifEmpty { "Scene ${sc + 1}" }
            } else {
                "Scene ${sc + 1}"
            }
            SceneInfo(index = sc, name = scName)
        }
        return PresetDetail(name = name, nScenes = nScenes, scenes = scenes)
    }

    class FrameAssembler {
        private var total: Int? = null
        private val chunks = HashMap<Int, ByteArray>()
        private var received = 0

        fun reset() {
            total = null
            chunks.clear()
            received = 0
        }

        fun feed(raw: ByteArray): SysExMessage? {
            if (raw.size < 14 || (raw.last().toInt() and 0xFF) != 0xF7) return null
            for (i in HEADER.indices) {
                if (raw[i] != HEADER[i]) return null
            }
            val kind = raw[8].toInt() and 0xFF
            val frameTotal = (raw[9].toInt() and 0x7F) or ((raw[10].toInt() and 0x7F) shl 7)
            val frameOff = (raw[11].toInt() and 0x7F) or ((raw[12].toInt() and 0x7F) shl 7)
            val nibLen = raw.size - 14
            val dataLen = nibLen / 2
            val data = ByteArray(dataLen)
            for (i in 0 until dataLen) {
                val hi = raw[13 + i * 2].toInt() and 0x0F
                val lo = raw[13 + i * 2 + 1].toInt() and 0x0F
                data[i] = ((hi shl 4) or lo).toByte()
            }

            if (frameOff == 0 || total != frameTotal) {
                total = frameTotal
                chunks.clear()
                received = 0
            }
            if (!chunks.containsKey(frameOff)) {
                chunks[frameOff] = data
                received += data.size
            }
            if (received < (total ?: Int.MAX_VALUE)) return null

            val full = ByteArray(total!!)
            for ((off, buf) in chunks) {
                if (off + buf.size <= full.size) {
                    System.arraycopy(buf, 0, full, off, buf.size)
                }
            }
            reset()

            if (full.size < 8) return null
            val cmd = readU32le(full, 0)
            val lzoLen = readU32le(full, 4)
            if (lzoLen < 0 || 8 + lzoLen > full.size) return null
            val payload = if (lzoLen > 0) {
                Lzo1x.decompress(full.copyOfRange(8, 8 + lzoLen))
            } else {
                ByteArray(0)
            }
            return SysExMessage(cmd = cmd, kind = kind, payload = payload)
        }
    }
}
