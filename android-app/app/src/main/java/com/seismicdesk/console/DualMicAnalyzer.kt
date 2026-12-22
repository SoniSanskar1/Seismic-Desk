package com.seismicdesk.console

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Result of analyzing one ~42 ms (2048-frame) 48 kHz audio chunk from the Redmi Note 8 Pro.
 */
data class AudioFeatures(
    val rms: Float,
    val centroidHz: Float,
    val lowRatio: Float,
    val midRatio: Float,
    val highRatio: Float,
    val lrDiff: Float,      // [-1, +1] Top-vs-Bottom mic loudness balance
    val itdSamples: Float,  // [-25, +25] Inter-mic arrival lag in 48 kHz samples
    val isStereo: Boolean,
)

/**
 * Pure Kotlin real-time acoustic DSP for the Redmi Note 8 Pro's top + bottom dual microphones:
 *  - Stereo L/R RMS & loudness balance (`lrDiff`)
 *  - Cross-correlation Inter-Mic Time Delay (`itdSamples`, ±25 samples = ±0.52 ms ≈ 18 cm)
 *  - 512-point Radix-2 FFT around the peak impact for 48 kHz spectral centroid & band ratios
 */
object DualMicAnalyzer {
    private const val FFT_SIZE = 512
    private const val MAX_ITD_LAG = 25

    fun analyze(pcm: ShortArray, readCount: Int, sampleRate: Int, isStereo: Boolean): AudioFeatures {
        val frameCount = if (isStereo) readCount / 2 else readCount
        if (frameCount < 64) {
            return AudioFeatures(0f, 0f, 0f, 0f, 0f, 0f, 0f, isStereo)
        }

        val left = FloatArray(frameCount)
        val right = FloatArray(frameCount)
        val mono = FloatArray(frameCount)

        var sumL = 0.0
        var sumR = 0.0
        var peakIdx = 0
        var peakAbs = 0f

        if (isStereo) {
            for (i in 0 until frameCount) {
                val l = pcm[i * 2] / 32768f
                val r = pcm[i * 2 + 1] / 32768f
                left[i] = l
                right[i] = r
                val m = 0.5f * (l + r)
                mono[i] = m
                sumL += (l * l).toDouble()
                sumR += (r * r).toDouble()
                val a = abs(m)
                if (a > peakAbs) {
                    peakAbs = a
                    peakIdx = i
                }
            }
        } else {
            for (i in 0 until frameCount) {
                val m = pcm[i] / 32768f
                left[i] = m
                right[i] = m
                mono[i] = m
                sumL += (m * m).toDouble()
                val a = abs(m)
                if (a > peakAbs) {
                    peakAbs = a
                    peakIdx = i
                }
            }
            sumR = sumL
        }

        val rmsL = sqrt(sumL / frameCount).toFloat()
        val rmsR = sqrt(sumR / frameCount).toFloat()
        val rms = if (isStereo) 0.5f * (rmsL + rmsR) else rmsL
        val lrDiff = if (isStereo) {
            ((rmsR - rmsL) / (rmsR + rmsL + 1e-6f)).coerceIn(-1f, 1f)
        } else {
            0f
        }

        // Compute Inter-Mic Time Delay (ITD) on crisp impacts (ignore silence floor)
        val itdSamples = if (isStereo && rms > 0.012f) {
            estimateItdLag(left, right, peakIdx)
        } else {
            0f
        }

        // Extract a 512-sample Hann-windowed slice centered around the loudest acoustic peak
        val half = FFT_SIZE / 2
        val start = (peakIdx - half).coerceIn(0, (frameCount - FFT_SIZE).coerceAtLeast(0))
        val re = FloatArray(FFT_SIZE)
        val im = FloatArray(FFT_SIZE)
        for (i in 0 until FFT_SIZE) {
            val idx = start + i
            val sample = if (idx < frameCount) mono[idx] else 0f
            val hann = (0.5 * (1.0 - cos(2.0 * PI * i / (FFT_SIZE - 1)))).toFloat()
            re[i] = sample * hann
        }

        fftInPlace(re, im)

        // Acoustic spectral centroid & Low (<500 Hz) / Mid (500-2500 Hz) / High (>2500 Hz) bands
        val binHz = sampleRate.toFloat() / FFT_SIZE
        var totalPower = 0.0
        var weightedHz = 0.0
        var lowE = 0.0
        var midE = 0.0
        var highE = 0.0

        for (k in 1 until FFT_SIZE / 2) {
            val hz = k * binHz
            val p = (re[k] * re[k] + im[k] * im[k]).toDouble()
            totalPower += p
            weightedHz += hz * p
            when {
                hz < 500f -> lowE += p
                hz < 2500f -> midE += p
                else -> highE += p
            }
        }

        val denom = totalPower + 1e-12
        return AudioFeatures(
            rms = rms,
            centroidHz = (weightedHz / denom).toFloat(),
            lowRatio = (lowE / denom).toFloat(),
            midRatio = (midE / denom).toFloat(),
            highRatio = (highE / denom).toFloat(),
            lrDiff = lrDiff,
            itdSamples = itdSamples,
            isStereo = isStereo,
        )
    }

    /**
     * Cross-correlates Top vs Bottom mic channels around the impact peak across [-25, +25] samples.
     * Positive lag => Channel R leads; Negative lag => Channel L leads.
     */
    private fun estimateItdLag(left: FloatArray, right: FloatArray, center: Int): Float {
        val winStart = (center - 160).coerceAtLeast(MAX_ITD_LAG)
        val winEnd = (center + 160).coerceAtMost(left.size - MAX_ITD_LAG - 1)
        if (winEnd <= winStart + 32) return 0f

        var bestLag = 0
        var bestCorr = -1.0
        for (lag in -MAX_ITD_LAG..MAX_ITD_LAG) {
            var sum = 0.0
            for (i in winStart until winEnd) {
                sum += (left[i] * right[i + lag]).toDouble()
            }
            if (sum > bestCorr) {
                bestCorr = sum
                bestLag = lag
            }
        }
        return bestLag.toFloat()
    }

    /** Fast in-place iterative Cooley-Tukey Radix-2 FFT (size must be power of 2). */
    private fun fftInPlace(re: FloatArray, im: FloatArray) {
        val n = re.size
        var j = 0
        for (i in 1 until n) {
            var bit = n shr 1
            while (j and bit != 0) {
                j = j xor bit
                bit = bit shr 1
            }
            j = j xor bit
            if (i < j) {
                val tr = re[i]; re[i] = re[j]; re[j] = tr
                val ti = im[i]; im[i] = im[j]; im[j] = ti
            }
        }
        var len = 2
        while (len <= n) {
            val ang = -2.0 * PI / len
            val wLenRe = cos(ang).toFloat()
            val wLenIm = sin(ang).toFloat()
            var i = 0
            while (i < n) {
                var wRe = 1f
                var wIm = 0f
                for (k in 0 until len / 2) {
                    val uRe = re[i + k]
                    val uIm = im[i + k]
                    val vRe = re[i + k + len / 2] * wRe - im[i + k + len / 2] * wIm
                    val vIm = re[i + k + len / 2] * wIm + im[i + k + len / 2] * wRe
                    re[i + k] = uRe + vRe
                    im[i + k] = uIm + vIm
                    re[i + k + len / 2] = uRe - vRe
                    im[i + k + len / 2] = uIm - vIm
                    val nextWRe = wRe * wLenRe - wIm * wLenIm
                    wIm = wRe * wLenIm + wIm * wLenRe
                    wRe = nextWRe
                }
                i += len
            }
            len = len shl 1
        }
    }
}
