package com.ampero2forge.stage

import java.io.ByteArrayOutputStream

/**
 * Pure-Kotlin LZO1X decompressor (bit-exact with miniLZO 2.10) and literal compressor.
 */
object Lzo1x {

    fun decompress(src: ByteArray): ByteArray {
        val n = src.size
        if (n == 0) return ByteArray(0)
        val out = ArrayList<Byte>(n * 2)
        var ip = 0

        fun u8(idx: Int): Int = src[idx].toInt() and 0xFF

        fun ext(startT: Int, base: Int): Int {
            var t = startT
            while (u8(ip) == 0) {
                t += 255
                ip++
            }
            t += base + u8(ip++)
            return t
        }

        fun lits(k: Int) {
            if (ip + k > n) throw IllegalStateException("LZO input overrun")
            for (i in 0 until k) out.add(src[ip++])
        }

        fun copy(mpos: Int, k: Int) {
            if (mpos < 0) throw IllegalStateException("LZO lookbehind overrun")
            for (i in 0 until k) out.add(out[mpos + i])
        }

        var state = 0 // 0=loop, 1=first_literal_run, 2=match, 3=match_done, 4=match_next
        var t = 0

        if (u8(0) > 17) {
            t = u8(0) - 17
            ip = 1
            if (t < 4) {
                state = 4
            } else {
                lits(t)
                state = 1
            }
        }

        while (ip < n) {
            when (state) {
                0 -> { // loop
                    t = u8(ip++)
                    if (t >= 16) {
                        state = 2
                    } else {
                        if (t == 0) t = ext(0, 15)
                        lits(t + 3)
                        state = 1
                    }
                }
                1 -> { // first_literal_run
                    t = u8(ip++)
                    if (t >= 16) {
                        state = 2
                    } else {
                        val mpos = out.size - 0x801 - (t shr 2) - (u8(ip++) shl 2)
                        copy(mpos, 3)
                        state = 3
                    }
                }
                2 -> { // match
                    if (t >= 64) {
                        val mpos = out.size - 1 - ((t shr 2) and 7) - (u8(ip++) shl 3)
                        copy(mpos, (t shr 5) + 1)
                    } else if (t >= 32) {
                        t = t and 31
                        if (t == 0) t = ext(0, 31)
                        val mpos = out.size - 1 - ((u8(ip) or (u8(ip + 1) shl 8)) shr 2)
                        ip += 2
                        copy(mpos, t + 2)
                    } else if (t >= 16) {
                        var mpos = out.size - ((t and 8) shl 11)
                        t = t and 7
                        if (t == 0) t = ext(0, 7)
                        mpos -= (u8(ip) or (u8(ip + 1) shl 8)) shr 2
                        ip += 2
                        if (mpos == out.size) break // EOF marker (11 00 00)
                        mpos -= 0x4000
                        copy(mpos, t + 2)
                    } else {
                        val mpos = out.size - 1 - (t shr 2) - (u8(ip++) shl 2)
                        copy(mpos, 2)
                    }
                    state = 3
                }
                3 -> { // match_done
                    t = u8(ip - 2) and 3
                    state = if (t == 0) 0 else 4
                }
                4 -> { // match_next
                    lits(t)
                    t = u8(ip++)
                    state = 2
                }
            }
        }

        val res = ByteArray(out.size)
        for (i in out.indices) res[i] = out[i]
        return res
    }

    /** Valid LZO1X literal-only encoder for short SysEx command payloads. */
    fun compressLiteral(src: ByteArray): ByteArray {
        if (src.isEmpty()) return ByteArray(0)
        val out = ByteArrayOutputStream(src.size + 8)
        val k = src.size
        if (k <= 238) {
            out.write(17 + k)
        } else {
            out.write(0)
            var rem = k - 18
            while (rem > 255) {
                out.write(0)
                rem -= 255
            }
            out.write(rem)
        }
        out.write(src)
        out.write(0x11)
        out.write(0x00)
        out.write(0x00)
        return out.toByteArray()
    }
}
