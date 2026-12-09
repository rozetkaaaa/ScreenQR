package com.screenqr.core

import android.graphics.Bitmap
import android.graphics.Color
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.EncodeHintType
import com.google.zxing.InvertedLuminanceSource
import com.google.zxing.LuminanceSource
import com.google.zxing.NotFoundException
import com.google.zxing.RGBLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.Result
import com.google.zxing.common.GlobalHistogramBinarizer
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.multi.qrcode.QRCodeMultiReader
import com.google.zxing.qrcode.QRCodeReader
import com.google.zxing.qrcode.QRCodeWriter
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * Multi-pass ZXing QR decoder optimized for phone screenshots:
 * 1. Full-frame QRCodeMultiReader + HybridBinarizer (standard bright UI & photos)
 * 2. Full-frame QRCodeMultiReader + GlobalHistogramBinarizer (flat digital UI screenshots)
 * 3. InvertedLuminanceSource (dark-mode white-on-black / neon QR codes)
 * 4. 2x2 overlapping tiles (18% overlap) + centered modal crop for dense/small QRs
 * 5. Optional 2x nearest-neighbor upscale rescue for tiny QRs when deep=true
 */
object QrDecoder {

    private val fastHints: Map<DecodeHintType, Any> = mapOf(
        DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE),
        DecodeHintType.CHARACTER_SET to "UTF-8",
        DecodeHintType.TRY_HARDER to true,
    )

    /**
     * Decodes QR codes from an Android [Bitmap] (ARGB_8888 or software-convertible).
     */
    fun decodeBitmap(bitmap: Bitmap, deep: Boolean = false): DecodeSummary {
        val softwareBitmap = if (bitmap.config != Bitmap.Config.ARGB_8888) {
            bitmap.copy(Bitmap.Config.ARGB_8888, false)
        } else {
            bitmap
        }
        val shouldRecycleCopy = softwareBitmap !== bitmap
        return try {
            val width = softwareBitmap.width
            val height = softwareBitmap.height
            val pixels = IntArray(width * height)
            softwareBitmap.getPixels(pixels, 0, width, 0, 0, width, height)
            decodePixels(pixels, width, height, deep)
        } finally {
            if (shouldRecycleCopy) {
                softwareBitmap.recycle()
            }
        }
    }

    /**
     * Pure JVM-testable multi-pass decoder operating directly on ARGB pixel buffers.
     */
    fun decodePixels(
        pixels: IntArray,
        width: Int,
        height: Int,
        deep: Boolean = false,
    ): DecodeSummary {
        val startNs = System.nanoTime()
        if (width <= 0 || height <= 0 || pixels.size < width * height) {
            return DecodeSummary(emptyList(), 0L, width, height)
        }

        val collected = mutableListOf<QrDetection>()
        val source = RGBLuminanceSource(width, height, pixels)

        // Pass 1: Multi-QR HybridBinarizer
        runMultiAndSinglePass(source, useGlobalHistogram = false, stage = "hybrid_multi", offsetX = 0, offsetY = 0, scale = 1f, fullW = width, fullH = height, out = collected)

        // Pass 2: Multi-QR GlobalHistogramBinarizer (excels on crisp digital screenshots)
        if (collected.isEmpty() || deep) {
            runMultiAndSinglePass(source, useGlobalHistogram = true, stage = "global_histogram", offsetX = 0, offsetY = 0, scale = 1f, fullW = width, fullH = height, out = collected)
        }

        // Pass 3: InvertedLuminanceSource for dark-mode QR codes
        if (collected.isEmpty() || deep) {
            val inverted = InvertedLuminanceSource(source)
            runMultiAndSinglePass(inverted, useGlobalHistogram = false, stage = "inverted_hybrid", offsetX = 0, offsetY = 0, scale = 1f, fullW = width, fullH = height, out = collected)
            if (collected.isEmpty() || deep) {
                runMultiAndSinglePass(inverted, useGlobalHistogram = true, stage = "inverted_global", offsetX = 0, offsetY = 0, scale = 1f, fullW = width, fullH = height, out = collected)
            }
        }

        // Pass 4: 2x2 overlapping tiled rescue + center modal crop for small/dense QRs
        if ((collected.isEmpty() || deep) && width >= 320 && height >= 320) {
            runTiledRescue(pixels, width, height, upscale = false, out = collected)
        }

        // Pass 5: 2x nearest-neighbor upscaled tiled rescue if still empty
        if (collected.isEmpty() && width >= 240 && height >= 240 && width <= 2600 && height <= 3600) {
            runTiledRescue(pixels, width, height, upscale = true, out = collected)
        }

        val deduplicated = deduplicateDetections(collected)
            .sortedWith(compareBy<QrDetection> { it.boundingBox.top / 48 }.thenBy { it.boundingBox.left })

        val elapsedMs = ((System.nanoTime() - startNs) / 1_000_000L).coerceAtLeast(1L)
        return DecodeSummary(
            detections = deduplicated,
            elapsedMs = elapsedMs,
            imageWidth = width,
            imageHeight = height,
        )
    }

    /**
     * Generates a crisp black-on-white QR code [Bitmap] for in-app testing.
     */
    fun encodeToBitmap(content: String, sizePx: Int = 512): Bitmap {
        val hints = mapOf(
            EncodeHintType.CHARACTER_SET to "UTF-8",
            EncodeHintType.ERROR_CORRECTION to ErrorCorrectionLevel.M,
            EncodeHintType.MARGIN to 2,
        )
        val matrix = QRCodeWriter().encode(content, BarcodeFormat.QR_CODE, sizePx, sizePx, hints)
        val pixels = IntArray(sizePx * sizePx)
        for (y in 0 until sizePx) {
            val rowOffset = y * sizePx
            for (x in 0 until sizePx) {
                pixels[rowOffset + x] = if (matrix.get(x, y)) Color.BLACK else Color.WHITE
            }
        }
        return Bitmap.createBitmap(pixels, sizePx, sizePx, Bitmap.Config.ARGB_8888)
    }

    private fun runMultiAndSinglePass(
        source: LuminanceSource,
        useGlobalHistogram: Boolean,
        stage: String,
        offsetX: Int,
        offsetY: Int,
        scale: Float,
        fullW: Int,
        fullH: Int,
        out: MutableList<QrDetection>,
    ) {
        val binarizer = if (useGlobalHistogram) {
            GlobalHistogramBinarizer(source)
        } else {
            HybridBinarizer(source)
        }
        val bitmap = BinaryBitmap(binarizer)
        val multiReader = QRCodeMultiReader()
        val foundInMulti = try {
            val results = multiReader.decodeMultiple(bitmap, fastHints)
            var added = 0
            for (result in results) {
                if (!result.text.isNullOrEmpty()) {
                    out.add(toDetection(result, stage, offsetX, offsetY, scale, fullW, fullH))
                    added++
                }
            }
            added > 0
        } catch (_: NotFoundException) {
            false
        } catch (_: ReaderException) {
            false
        } catch (_: ArrayIndexOutOfBoundsException) {
            false
        }

        if (!foundInMulti) {
            val singleReader = QRCodeReader()
            try {
                val result = singleReader.decode(bitmap, fastHints)
                if (!result.text.isNullOrEmpty()) {
                    out.add(toDetection(result, "${stage}_single", offsetX, offsetY, scale, fullW, fullH))
                }
            } catch (_: ReaderException) {
                // No QR in this pass
            } catch (_: ArrayIndexOutOfBoundsException) {
                // Guard against rare malformed finder geometry
            }
        }
    }

    private fun runTiledRescue(
        pixels: IntArray,
        width: Int,
        height: Int,
        upscale: Boolean,
        out: MutableList<QrDetection>,
    ) {
        val tiles = buildTiles(width, height)
        val stagePrefix = if (upscale) "tiled_2x_upscale" else "tiled_2x2"

        for ((index, tile) in tiles.withIndex()) {
            val rawTile = cropPixels(pixels, width, tile.x, tile.y, tile.w, tile.h)
            val (tilePixels, tileW, tileH, scale) = if (upscale) {
                // Keep memory bounded while sharpening tiny QR modules
                if (tile.w <= 1080 && tile.h <= 1400) {
                    val up = upscaleNearest2x(rawTile, tile.w, tile.h)
                    Quad(up, tile.w * 2, tile.h * 2, 2f)
                } else {
                    Quad(rawTile, tile.w, tile.h, 1f)
                }
            } else {
                Quad(rawTile, tile.w, tile.h, 1f)
            }

            val source = RGBLuminanceSource(tileW, tileH, tilePixels)
            val before = out.size
            runMultiAndSinglePass(source, useGlobalHistogram = false, stage = "${stagePrefix}_h$index", offsetX = tile.x, offsetY = tile.y, scale = scale, fullW = width, fullH = height, out = out)
            if (out.size == before) {
                runMultiAndSinglePass(source, useGlobalHistogram = true, stage = "${stagePrefix}_g$index", offsetX = tile.x, offsetY = tile.y, scale = scale, fullW = width, fullH = height, out = out)
            }
            if (out.size == before) {
                val inv = InvertedLuminanceSource(source)
                runMultiAndSinglePass(inv, useGlobalHistogram = false, stage = "${stagePrefix}_i$index", offsetX = tile.x, offsetY = tile.y, scale = scale, fullW = width, fullH = height, out = out)
            }
        }
    }

    private data class TileSpec(val x: Int, val y: Int, val w: Int, val h: Int)
    private data class Quad(val pixels: IntArray, val w: Int, val h: Int, val scale: Float)

    private fun buildTiles(width: Int, height: Int): List<TileSpec> {
        val tiles = mutableListOf<TileSpec>()
        // 1. Center modal tile (62% x 62% centered — catches payment dialogs & 2FA modals immediately)
        val cw = (width * 0.62f).roundToInt().coerceAtLeast(1)
        val ch = (height * 0.62f).roundToInt().coerceAtLeast(1)
        tiles.add(TileSpec((width - cw) / 2, (height - ch) / 2, cw, ch))

        // 2. 2x2 overlapping grid (18% overlap across both axes)
        val overlapX = (width * 0.18f).roundToInt()
        val overlapY = (height * 0.18f).roundToInt()
        val halfW = (width / 2) + (overlapX / 2)
        val halfH = (height / 2) + (overlapY / 2)

        val xStarts = listOf(0, (width - halfW).coerceAtLeast(0))
        val yStarts = listOf(0, (height - halfH).coerceAtLeast(0))
        for (ty in yStarts) {
            for (tx in xStarts) {
                val tw = min(halfW, width - tx).coerceAtLeast(1)
                val th = min(halfH, height - ty).coerceAtLeast(1)
                tiles.add(TileSpec(tx, ty, tw, th))
            }
        }
        return tiles
    }

    private fun cropPixels(
        src: IntArray,
        srcWidth: Int,
        x: Int,
        y: Int,
        w: Int,
        h: Int,
    ): IntArray {
        val dst = IntArray(w * h)
        for (row in 0 until h) {
            System.arraycopy(src, (y + row) * srcWidth + x, dst, row * w, w)
        }
        return dst
    }

    private fun upscaleNearest2x(src: IntArray, w: Int, h: Int): IntArray {
        val outW = w * 2
        val outH = h * 2
        val dst = IntArray(outW * outH)
        for (y in 0 until h) {
            val srcRow = y * w
            val dstRow1 = (y * 2) * outW
            val dstRow2 = dstRow1 + outW
            for (x in 0 until w) {
                val p = src[srcRow + x]
                val dx = x * 2
                dst[dstRow1 + dx] = p
                dst[dstRow1 + dx + 1] = p
                dst[dstRow2 + dx] = p
                dst[dstRow2 + dx + 1] = p
            }
        }
        return dst
    }

    private fun toDetection(
        result: Result,
        stage: String,
        offsetX: Int,
        offsetY: Int,
        scale: Float,
        fullW: Int,
        fullH: Int,
    ): QrDetection {
        val points = result.resultPoints
        val box = if (points != null && points.isNotEmpty()) {
            var minX = Float.MAX_VALUE
            var minY = Float.MAX_VALUE
            var maxX = Float.MIN_VALUE
            var maxY = Float.MIN_VALUE
            for (pt in points) {
                if (pt == null) continue
                val gx = offsetX + (pt.x / scale)
                val gy = offsetY + (pt.y / scale)
                if (gx < minX) minX = gx
                if (gy < minY) minY = gy
                if (gx > maxX) maxX = gx
                if (gy > maxY) maxY = gy
            }
            if (minX <= maxX && minY <= maxY) {
                val padX = ((maxX - minX) * 0.18f).coerceAtLeast(8f)
                val padY = ((maxY - minY) * 0.18f).coerceAtLeast(8f)
                QrBoundingBox(
                    left = (minX - padX).roundToInt().coerceIn(0, fullW),
                    top = (minY - padY).roundToInt().coerceIn(0, fullH),
                    right = (maxX + padX).roundToInt().coerceIn(0, fullW),
                    bottom = (maxY + padY).roundToInt().coerceIn(0, fullH),
                )
            } else {
                QrBoundingBox(offsetX, offsetY, fullW, fullH)
            }
        } else {
            QrBoundingBox(offsetX, offsetY, fullW, fullH)
        }

        return QrDetection(
            rawText = result.text,
            symbology = result.barcodeFormat?.name ?: "QR_CODE",
            boundingBox = box,
            stage = stage,
        )
    }

    private fun deduplicateDetections(items: List<QrDetection>): List<QrDetection> {
        val kept = mutableListOf<QrDetection>()
        for (candidate in items) {
            val isDuplicate = kept.any { existing ->
                if (existing.rawText != candidate.rawText) return@any false
                val iou = computeIoU(existing.boundingBox, candidate.boundingBox)
                if (iou >= 0.35f) return@any true
                val maxDim = max(
                    max(existing.boundingBox.width, existing.boundingBox.height),
                    max(candidate.boundingBox.width, candidate.boundingBox.height),
                ).coerceAtLeast(40)
                val dx = abs(existing.boundingBox.centerX - candidate.boundingBox.centerX)
                val dy = abs(existing.boundingBox.centerY - candidate.boundingBox.centerY)
                dx <= maxDim / 2 && dy <= maxDim / 2
            }
            if (!isDuplicate) {
                kept.add(candidate)
            }
        }
        return kept
    }

    private fun computeIoU(a: QrBoundingBox, b: QrBoundingBox): Float {
        val ix1 = max(a.left, b.left)
        val iy1 = max(a.top, b.top)
        val ix2 = min(a.right, b.right)
        val iy2 = min(a.bottom, b.bottom)
        val inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
        if (inter == 0) return 0f
        val union = a.area + b.area - inter
        return if (union <= 0) 0f else inter.toFloat() / union.toFloat()
    }
}
