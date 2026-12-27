package com.ampero2forge.stage

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.LockOpen
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// Dieter Rams / Swiss Grid / Industrial Audio Hardware Palette
private val BgObsidian = Color(0xFF0B0B0C)
private val SurfaceDark = Color(0xFF121214)
private val SurfaceHi = Color(0xFF1A1A1E)
private val LineHairline = Color(0xFF242429)
private val LineHi = Color(0xFF34343B)
private val InkPrimary = Color(0xFFF5F5F7)
private val InkDim = Color(0xFFA1A1AA)
private val InkMuted = Color(0xFF64646D)
private val SignalOrange = Color(0xFFFF5500)
private val SignalOrangeSoft = Color(0x24FF5500)
private val LedOk = Color(0xFF16C784)
private val LedWarn = Color(0xFFF59E0B)
private val LedErr = Color(0xFFEF4444)

class MainActivity : ComponentActivity() {
    private lateinit var midiClient: AmperoMidiClient

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Keep Pixel screen awake on stage
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.statusBarColor = 0xFF121214.toInt()
        window.navigationBarColor = 0xFF0B0B0C.toInt()

        midiClient = AmperoMidiClient(this)
        midiClient.start()

        setContent {
            val uiState by midiClient.state.collectAsState()
            StageDeckScreen(
                state = uiState,
                onReconnect = { midiClient.reconnect() },
                onSelectPreset = { midiClient.selectPreset(it) },
                onSelectScene = { midiClient.selectScene(it) },
            )
        }
    }

    override fun onDestroy() {
        midiClient.stop()
        super.onDestroy()
    }
}

@Composable
fun StageDeckScreen(
    state: StageUiState,
    onReconnect: () -> Unit,
    onSelectPreset: (Int) -> Unit,
    onSelectScene: (Int) -> Unit,
) {
    var isLocked by remember { mutableStateOf(false) }

    val visiblePresets = remember(state.presets, state.currentPresetIdx) {
        state.presets.filter {
            (it.index >= 128 && it.name.isNotBlank() && it.name != "Empty") ||
                it.index == state.currentPresetIdx
        }
    }

    val curPos = visiblePresets.indexOfFirst { it.index == state.currentPresetIdx }
    val curPreset = if (curPos >= 0) visiblePresets[curPos] else state.presets.getOrNull(state.currentPresetIdx)
    val prevPreset = if (curPos > 0) visiblePresets[curPos - 1] else null
    val nextPreset = if (curPos in 0 until visiblePresets.lastIndex) visiblePresets[curPos + 1] else null

    val listState = rememberLazyListState()
    LaunchedEffect(curPos) {
        if (curPos >= 0) {
            val target = (curPos - 2).coerceAtLeast(0)
            listState.animateScrollToItem(target)
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(BgObsidian)
            .statusBarsPadding()
    ) {
        // 1. Machined Top Rail
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(SurfaceDark)
                .padding(horizontal = 16.dp, vertical = 13.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                modifier = Modifier.weight(1f),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                val ledColor = when (state.level) {
                    ConnectionLevel.ONLINE -> LedOk
                    ConnectionLevel.ERROR -> LedErr
                    else -> LedWarn
                }
                Box(
                    modifier = Modifier
                        .size(9.dp)
                        .clip(CircleShape)
                        .background(ledColor)
                )
                Spacer(Modifier.width(10.dp))
                Text(
                    text = state.statusText,
                    color = InkDim,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.SemiBold,
                    letterSpacing = 0.8.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }

            Spacer(Modifier.width(10.dp))

            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                // SYNC button
                Row(
                    modifier = Modifier
                        .height(36.dp)
                        .clip(RoundedCornerShape(3.dp))
                        .background(SurfaceHi)
                        .border(1.dp, LineHi, RoundedCornerShape(3.dp))
                        .clickable { onReconnect() }
                        .padding(horizontal = 11.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    Icon(
                        imageVector = Icons.Default.Refresh,
                        contentDescription = "Sync",
                        tint = InkPrimary,
                        modifier = Modifier.size(15.dp),
                    )
                    Text(
                        text = "SYNC",
                        color = InkPrimary,
                        fontFamily = FontFamily.Monospace,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 0.8.sp,
                    )
                }

                // LOCK button
                Box(
                    modifier = Modifier
                        .size(width = 40.dp, height = 36.dp)
                        .clip(RoundedCornerShape(3.dp))
                        .background(if (isLocked) SignalOrange else SurfaceHi)
                        .border(1.dp, if (isLocked) SignalOrange else LineHi, RoundedCornerShape(3.dp))
                        .clickable { isLocked = !isLocked },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = if (isLocked) Icons.Default.Lock else Icons.Default.LockOpen,
                        contentDescription = if (isLocked) "Unlock" else "Lock",
                        tint = if (isLocked) BgObsidian else InkPrimary,
                        modifier = Modifier.size(17.dp),
                    )
                }
            }
        }
        HorizontalDivider(thickness = 1.dp, color = LineHairline)

        // 2. Asymmetrical Primary Stage Readout
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(IntrinsicSize.Min)
                .background(BgObsidian)
        ) {
            Box(
                modifier = Modifier
                    .width(4.dp)
                    .fillMaxHeight()
                    .background(SignalOrange)
            )
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 18.dp, vertical = 18.dp),
                verticalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                Text(
                    text = curPreset?.slot ?: "---",
                    color = SignalOrange,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 2.sp,
                )
                Text(
                    text = curPreset?.name ?: "Connect Ampero II",
                    color = InkPrimary,
                    fontSize = 40.sp,
                    lineHeight = 42.sp,
                    fontWeight = FontWeight.ExtraBold,
                    letterSpacing = (-1.0).sp,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
        HorizontalDivider(thickness = 1.dp, color = LineHairline)

        // Prev / Next Split Rail
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(IntrinsicSize.Min)
                .background(SurfaceDark)
        ) {
            Column(
                modifier = Modifier
                    .weight(1f)
                    .clickable(enabled = !isLocked && prevPreset != null) {
                        prevPreset?.let { onSelectPreset(it.index) }
                    }
                    .padding(horizontal = 16.dp, vertical = 11.dp),
                verticalArrangement = Arrangement.spacedBy(2.dp),
            ) {
                Text(
                    text = "← B  ${prevPreset?.slot ?: "---"}",
                    color = InkMuted,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.sp,
                )
                Text(
                    text = prevPreset?.name ?: "—",
                    color = InkDim,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Box(
                modifier = Modifier
                    .width(1.dp)
                    .fillMaxHeight()
                    .background(LineHairline)
            )
            Column(
                modifier = Modifier
                    .weight(1f)
                    .clickable(enabled = !isLocked && nextPreset != null) {
                        nextPreset?.let { onSelectPreset(it.index) }
                    }
                    .padding(horizontal = 16.dp, vertical = 11.dp),
                horizontalAlignment = Alignment.End,
                verticalArrangement = Arrangement.spacedBy(2.dp),
            ) {
                Text(
                    text = "${nextPreset?.slot ?: "---"}  A →",
                    color = InkMuted,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.sp,
                )
                Text(
                    text = nextPreset?.name ?: "—",
                    color = InkDim,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    textAlign = TextAlign.End,
                )
            }
        }
        HorizontalDivider(thickness = 1.dp, color = LineHairline)

        // 3. Tactile Scene Keycaps (01..04)
        val scenes = state.detail?.scenes ?: listOf(
            SceneInfo(0, "Scene 1"),
            SceneInfo(1, "Scene 2"),
            SceneInfo(2, "Scene 3"),
            SceneInfo(3, "Scene 4"),
        )
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(IntrinsicSize.Min)
                .background(SurfaceDark)
        ) {
            scenes.forEachIndexed { idx, sc ->
                val active = sc.index == state.currentSceneIdx
                Column(
                    modifier = Modifier
                        .weight(1f)
                        .background(if (active) SignalOrangeSoft else Color.Transparent)
                        .clickable(enabled = !isLocked) { onSelectScene(sc.index) }
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(3.dp)
                            .background(if (active) SignalOrange else Color.Transparent)
                    )
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 6.dp, vertical = 11.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Text(
                            text = "0${sc.index + 1}",
                            color = if (active) SignalOrange else InkMuted,
                            fontFamily = FontFamily.Monospace,
                            fontSize = 10.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = 1.sp,
                        )
                        Text(
                            text = sc.name,
                            color = if (active) InkPrimary else InkDim,
                            fontSize = 13.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                if (idx < scenes.lastIndex) {
                    Box(
                        modifier = Modifier
                            .width(1.dp)
                            .fillMaxHeight()
                            .background(LineHairline)
                    )
                }
            }
        }
        HorizontalDivider(thickness = 1.dp, color = LineHairline)

        // 4. Glanceable Swiss Patch List
        LazyColumn(
            state = listState,
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .background(BgObsidian)
        ) {
            items(visiblePresets, key = { it.index }) { p ->
                val isCur = p.index == state.currentPresetIdx
                val isNeighbor = !isCur && (p.index == prevPreset?.index || p.index == nextPreset?.index)
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(IntrinsicSize.Min)
                        .background(
                            when {
                                isCur -> SurfaceHi
                                isNeighbor -> SurfaceDark
                                else -> BgObsidian
                            }
                        )
                        .clickable(enabled = !isLocked) { onSelectPreset(p.index) },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(
                        modifier = Modifier
                            .width(4.dp)
                            .fillMaxHeight()
                            .background(
                                when {
                                    isCur -> SignalOrange
                                    isNeighbor -> LineHi
                                    else -> Color.Transparent
                                }
                            )
                    )
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 18.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = p.slot,
                            color = when {
                                isCur -> SignalOrange
                                isNeighbor -> InkDim
                                else -> InkMuted
                            },
                            fontFamily = FontFamily.Monospace,
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.width(74.dp),
                        )
                        Text(
                            text = p.name,
                            color = when {
                                isCur -> InkPrimary
                                isNeighbor -> Color(0xFFD4D4D8)
                                else -> InkDim
                            },
                            fontSize = 23.sp,
                            fontWeight = if (isCur) FontWeight.ExtraBold else FontWeight.Bold,
                            letterSpacing = (-0.5).sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                HorizontalDivider(thickness = 1.dp, color = LineHairline)
            }
        }
    }
}
