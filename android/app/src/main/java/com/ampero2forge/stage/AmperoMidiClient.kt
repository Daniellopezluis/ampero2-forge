package com.ampero2forge.stage

import android.content.Context
import android.media.midi.MidiDevice
import android.media.midi.MidiDeviceInfo
import android.media.midi.MidiInputPort
import android.media.midi.MidiManager
import android.media.midi.MidiOutputPort
import android.media.midi.MidiReceiver
import android.os.Build
import android.os.Handler
import android.os.Looper
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeout
import java.io.ByteArrayOutputStream
import java.util.concurrent.CopyOnWriteArrayList

enum class ConnectionLevel { WAITING, SYNCING, ONLINE, ERROR }

data class StageUiState(
    val level: ConnectionLevel = ConnectionLevel.WAITING,
    val statusText: String = "WAITING FOR USB-C",
    val firmware: String = "",
    val presets: List<PresetEntry> = emptyList(),
    val currentPresetIdx: Int = 128,
    val currentSceneIdx: Int = 0,
    val detail: PresetDetail? = null,
)

class AmperoMidiClient(context: Context) {
    private val midiManager = context.getSystemService(Context.MIDI_SERVICE) as MidiManager
    private val mainHandler = Handler(Looper.getMainLooper())
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    private val _state = MutableStateFlow(StageUiState())
    val state: StateFlow<StageUiState> = _state.asStateFlow()

    private var midiDevice: MidiDevice? = null
    private var inputPort: MidiInputPort? = null   // we SEND to device's input port
    private var outputPort: MidiOutputPort? = null // we RECEIVE from device's output port
    private var pollJob: Job? = null

    private val assembler = AmperoProtocol.FrameAssembler()
    private val sysexBuf = ByteArrayOutputStream(512)
    private var inSysEx = false

    private data class Waiter(val expectCmd: Int, val deferred: CompletableDeferred<ByteArray>)
    private val waiters = CopyOnWriteArrayList<Waiter>()

    private val receiver = object : MidiReceiver() {
        override fun onSend(msg: ByteArray, offset: Int, count: Int, timestamp: Long) {
            for (i in offset until (offset + count)) {
                val b = msg[i].toInt() and 0xFF
                if (b == 0xF0) {
                    sysexBuf.reset()
                    sysexBuf.write(b)
                    inSysEx = true
                } else if (inSysEx) {
                    sysexBuf.write(b)
                    if (b == 0xF7) {
                        inSysEx = false
                        val frame = sysexBuf.toByteArray()
                        sysexBuf.reset()
                        handleFrame(frame)
                    } else if (sysexBuf.size() > 2048) {
                        inSysEx = false
                        sysexBuf.reset()
                    }
                }
            }
        }
    }

    private val deviceCallback = object : MidiManager.DeviceCallback() {
        override fun onDeviceAdded(device: MidiDeviceInfo) {
            if (midiDevice == null && isAmpero(device)) {
                openDevice(device)
            }
        }

        override fun onDeviceRemoved(device: MidiDeviceInfo) {
            if (midiDevice?.info?.id == device.id) {
                disconnect()
                _state.update {
                    it.copy(
                        level = ConnectionLevel.WAITING,
                        statusText = "DISCONNECTED // PLUG USB-C"
                    )
                }
            }
        }
    }

    fun start() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            midiManager.registerDeviceCallback(
                MidiManager.TRANSPORT_MIDI_BYTE_STREAM,
                { r -> mainHandler.post(r) },
                deviceCallback
            )
        } else {
            @Suppress("DEPRECATION")
            midiManager.registerDeviceCallback(deviceCallback, mainHandler)
        }
        scanAndConnect()
    }

    fun reconnect() {
        scope.launch {
            _state.update {
                it.copy(level = ConnectionLevel.SYNCING, statusText = "RECONNECTING USB-MIDI...")
            }
            disconnect()
            delay(200)
            scanAndConnect()
        }
    }

    fun stop() {
        try {
            midiManager.unregisterDeviceCallback(deviceCallback)
        } catch (_: Exception) {}
        disconnect()
    }

    private fun isAmpero(info: MidiDeviceInfo): Boolean {
        val props = info.properties
        val name = props.getString(MidiDeviceInfo.PROPERTY_NAME) ?: ""
        val product = props.getString(MidiDeviceInfo.PROPERTY_PRODUCT) ?: ""
        val mfr = props.getString(MidiDeviceInfo.PROPERTY_MANUFACTURER) ?: ""
        val combined = "$name $product $mfr".lowercase()
        return combined.contains("ampero") || combined.contains("hotone")
    }

    private fun scanAndConnect() {
        val devices: Collection<MidiDeviceInfo> =
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                midiManager.getDevicesForTransport(MidiManager.TRANSPORT_MIDI_BYTE_STREAM)
            } else {
                @Suppress("DEPRECATION")
                midiManager.devices.toList()
            }

        val target = devices.firstOrNull { isAmpero(it) }
            ?: devices.firstOrNull { it.inputPortCount > 0 && it.outputPortCount > 0 }

        if (target == null) {
            _state.update {
                it.copy(level = ConnectionLevel.WAITING, statusText = "WAITING FOR USB-C")
            }
            return
        }
        openDevice(target)
    }

    private fun openDevice(info: MidiDeviceInfo) {
        _state.update {
            it.copy(level = ConnectionLevel.SYNCING, statusText = "SYNCING AMPERO II...")
        }
        midiManager.openDevice(info, { device ->
            if (device == null) {
                _state.update {
                    it.copy(level = ConnectionLevel.ERROR, statusText = "FAILED TO OPEN USB-MIDI")
                }
                return@openDevice
            }
            midiDevice = device
            inputPort = device.openInputPort(0)
            outputPort = device.openOutputPort(0)
            if (inputPort == null || outputPort == null) {
                disconnect()
                _state.update {
                    it.copy(level = ConnectionLevel.ERROR, statusText = "MIDI PORTS UNAVAILABLE")
                }
                return@openDevice
            }
            assembler.reset()
            sysexBuf.reset()
            inSysEx = false
            outputPort?.connect(receiver)
            scope.launch { performInitialSync() }
        }, mainHandler)
    }

    fun disconnect() {
        pollJob?.cancel()
        pollJob = null
        waiters.forEach { it.deferred.cancel() }
        waiters.clear()
        assembler.reset()
        try { outputPort?.disconnect(receiver) } catch (_: Exception) {}
        try { outputPort?.close() } catch (_: Exception) {}
        try { inputPort?.close() } catch (_: Exception) {}
        try { midiDevice?.close() } catch (_: Exception) {}
        outputPort = null
        inputPort = null
        midiDevice = null
    }

    private suspend fun performInitialSync() {
        try {
            sendCmd(AmperoProtocol.CMD_CONNECT, ByteArray(0), kind = 0x12)
            delay(140)

            val fwBytes = runCatching {
                requestCmd(AmperoProtocol.CMD_FIRMWARE, ByteArray(0), AmperoProtocol.CMD_FIRMWARE, 0x11, 2500)
            }.getOrNull()
            val fw = fwBytes?.let { AmperoProtocol.decodeCStr(it) }.orEmpty()

            val curPresetBytes = requestCmd(AmperoProtocol.CMD_CURRENT_PRESET, ByteArray(0), AmperoProtocol.CMD_CURRENT_PRESET, 0x11, 2500)
            val curIdx = AmperoProtocol.readU32le(curPresetBytes, 0)

            val curSceneBytes = requestCmd(AmperoProtocol.CMD_CURRENT_SCENE, ByteArray(0), AmperoProtocol.CMD_CURRENT_SCENE, 0x11, 2500)
            val curSc = if (curSceneBytes.isNotEmpty()) curSceneBytes[0].toInt() and 0xFF else 0

            val detail = fetchPresetDetail(curIdx)
            val slotsPerBank = detail?.nScenes?.takeIf { it in 3..5 } ?: 4
            val modelLabel = when (slotsPerBank) {
                3 -> "AMPERO II STOMP"
                5 -> "AMPERO II STAGE"
                else -> "AMPERO II"
            }

            val listBytes = requestCmd(AmperoProtocol.CMD_PRESET_LIST, ByteArray(0), AmperoProtocol.CMD_PRESET_LIST, 0x11, 5000)
            val presets = AmperoProtocol.decodePresetList(listBytes, slotsPerBank)

            _state.update {
                it.copy(
                    level = ConnectionLevel.ONLINE,
                    statusText = if (fw.isNotEmpty()) "ONLINE // $modelLabel $fw" else "ONLINE // $modelLabel",
                    firmware = fw,
                    presets = presets,
                    currentPresetIdx = curIdx,
                    currentSceneIdx = curSc,
                    detail = detail,
                )
            }
            startPolling()
        } catch (e: Exception) {
            _state.update {
                it.copy(level = ConnectionLevel.ERROR, statusText = "SYNC ERR: ${e.message ?: "TIMEOUT"}")
            }
        }
    }

    private fun startPolling() {
        pollJob?.cancel()
        pollJob = scope.launch {
            while (isActive && midiDevice != null) {
                delay(550)
                try {
                    val pBytes = requestCmd(AmperoProtocol.CMD_CURRENT_PRESET, ByteArray(0), AmperoProtocol.CMD_CURRENT_PRESET, 0x11, 1200)
                    val newIdx = AmperoProtocol.readU32le(pBytes, 0)
                    val sBytes = requestCmd(AmperoProtocol.CMD_CURRENT_SCENE, ByteArray(0), AmperoProtocol.CMD_CURRENT_SCENE, 0x11, 1200)
                    val newSc = if (sBytes.isNotEmpty()) sBytes[0].toInt() and 0xFF else 0

                    val cur = _state.value
                    if (newIdx != cur.currentPresetIdx) {
                        val detail = fetchPresetDetail(newIdx)
                        _state.update {
                            it.copy(currentPresetIdx = newIdx, currentSceneIdx = newSc, detail = detail)
                        }
                    } else if (newSc != cur.currentSceneIdx) {
                        _state.update { it.copy(currentSceneIdx = newSc) }
                    }
                } catch (_: Exception) {
                    // Ignore transient timeouts during fast stomping
                }
            }
        }
    }

    private suspend fun fetchPresetDetail(idx: Int): PresetDetail? {
        return runCatching {
            val resp = requestCmd(
                AmperoProtocol.CMD_PRESET_DUMP,
                AmperoProtocol.u32le(idx),
                AmperoProtocol.CMD_PRESET_DUMP,
                0x11,
                3500
            )
            if (resp.size > 4) AmperoProtocol.decodePresetTLV(resp.copyOfRange(4, resp.size)) else null
        }.getOrNull()
    }

    fun selectPreset(idx: Int) {
        if (midiDevice == null) return
        scope.launch {
            sendCmd(AmperoProtocol.CMD_CURRENT_PRESET, AmperoProtocol.u32le(idx), kind = 0x12)
            delay(120)
            val detail = fetchPresetDetail(idx)
            _state.update { it.copy(currentPresetIdx = idx, currentSceneIdx = 0, detail = detail) }
        }
    }

    fun selectScene(sc: Int) {
        if (midiDevice == null) return
        scope.launch {
            sendCmd(AmperoProtocol.CMD_CURRENT_SCENE, byteArrayOf((sc and 0xFF).toByte()), kind = 0x12)
            _state.update { it.copy(currentSceneIdx = sc) }
        }
    }

    private fun sendCmd(cmd: Int, payload: ByteArray, kind: Int = 0x11) {
        val port = inputPort ?: return
        val frames = AmperoProtocol.encodeSysEx(cmd, payload, kind)
        for (f in frames) {
            port.send(f, 0, f.size)
        }
    }

    private suspend fun requestCmd(
        cmd: Int,
        payload: ByteArray,
        expectCmd: Int,
        kind: Int = 0x11,
        timeoutMs: Long = 3000L,
    ): ByteArray {
        val deferred = CompletableDeferred<ByteArray>()
        val w = Waiter(expectCmd, deferred)
        waiters.add(w)
        sendCmd(cmd, payload, kind)
        return try {
            withTimeout(timeoutMs) { deferred.await() }
        } finally {
            waiters.remove(w)
        }
    }

    private fun handleFrame(raw: ByteArray) {
        val msg = runCatching { assembler.feed(raw) }.getOrNull() ?: return
        val matched = waiters.firstOrNull { it.expectCmd == msg.cmd }
        if (matched != null) {
            waiters.remove(matched)
            matched.deferred.complete(msg.payload)
            return
        }
        // Unsolicited hardware push updates
        if (msg.cmd == AmperoProtocol.CMD_CURRENT_PRESET && msg.payload.size >= 4) {
            val newIdx = AmperoProtocol.readU32le(msg.payload, 0)
            if (newIdx != _state.value.currentPresetIdx) {
                scope.launch {
                    val detail = fetchPresetDetail(newIdx)
                    _state.update { it.copy(currentPresetIdx = newIdx, detail = detail) }
                }
            }
        } else if (msg.cmd == AmperoProtocol.CMD_CURRENT_SCENE && msg.payload.isNotEmpty()) {
            val newSc = msg.payload[0].toInt() and 0xFF
            if (newSc != _state.value.currentSceneIdx) {
                _state.update { it.copy(currentSceneIdx = newSc) }
            }
        }
    }
}
