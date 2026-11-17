//! Spike: monophonic pitch detection for the microphone as plain WebAssembly.
//!
//! No wasm-bindgen: the module exports a few `extern "C"` functions and one static input buffer in linear
//! memory. The caller writes samples straight into a `Float32Array` view of that buffer (no per-call copy
//! through JS arrays, no TextDecoder polyfill in the AudioWorklet) and calls a detector.
//!
//! Two detectors with the same call shape: `detect_yin` mirrors `frontend/js/pitch.js` so the numbers are
//! comparable, and `detect_mpm` is the McLeod pitch method (normalised square difference).
//! Both return the frequency in Hz, or 0.0 when the frame is too quiet or has no clear period;
//! `last_clarity` then holds the confidence (0..1) of the last successful call.

use core::ptr::{addr_of, addr_of_mut};

const MAX_FRAME: usize = 4096;
const MAX_LAG: usize = 2048;

static mut FRAME: [f32; MAX_FRAME] = [0.0; MAX_FRAME];
static mut SCRATCH: [f32; MAX_LAG + 2] = [0.0; MAX_LAG + 2];
static mut CLARITY: f32 = 0.0;

#[no_mangle]
pub extern "C" fn frame_ptr() -> *mut f32 {
    addr_of_mut!(FRAME) as *mut f32
}

#[no_mangle]
pub extern "C" fn frame_capacity() -> u32 {
    MAX_FRAME as u32
}

#[no_mangle]
pub extern "C" fn last_clarity() -> f32 {
    unsafe { CLARITY }
}

// ---- inner loops: scalar (four independent accumulators) or WebAssembly SIMD128 -------------------------

#[cfg(target_feature = "simd128")]
mod kernels {
    use core::arch::wasm32::*;

    #[inline]
    fn hsum(v: v128) -> f32 {
        f32x4_extract_lane::<0>(v) + f32x4_extract_lane::<1>(v) + f32x4_extract_lane::<2>(v) + f32x4_extract_lane::<3>(v)
    }

    /// sum((a[i] - b[i])^2)
    pub fn sqdiff(a: &[f32], b: &[f32]) -> f32 {
        let n = a.len().min(b.len());
        let chunks = n / 4;
        let mut acc = f32x4_splat(0.0);
        for c in 0..chunks {
            unsafe {
                let x = v128_load(a.as_ptr().add(c * 4) as *const v128);
                let y = v128_load(b.as_ptr().add(c * 4) as *const v128);
                let d = f32x4_sub(x, y);
                acc = f32x4_add(acc, f32x4_mul(d, d));
            }
        }
        let mut s = hsum(acc);
        for i in chunks * 4..n {
            let d = a[i] - b[i];
            s += d * d;
        }
        s
    }

    /// sum(a[i] * b[i])
    pub fn dot(a: &[f32], b: &[f32]) -> f32 {
        let n = a.len().min(b.len());
        let chunks = n / 4;
        let mut acc = f32x4_splat(0.0);
        for c in 0..chunks {
            unsafe {
                let x = v128_load(a.as_ptr().add(c * 4) as *const v128);
                let y = v128_load(b.as_ptr().add(c * 4) as *const v128);
                acc = f32x4_add(acc, f32x4_mul(x, y));
            }
        }
        let mut s = hsum(acc);
        for i in chunks * 4..n {
            s += a[i] * b[i];
        }
        s
    }
}

#[cfg(not(target_feature = "simd128"))]
mod kernels {
    pub fn sqdiff(a: &[f32], b: &[f32]) -> f32 {
        let n = a.len().min(b.len());
        let (mut s0, mut s1, mut s2, mut s3) = (0.0f32, 0.0f32, 0.0f32, 0.0f32);
        let mut i = 0;
        while i + 4 <= n {
            let (d0, d1, d2, d3) = (a[i] - b[i], a[i + 1] - b[i + 1], a[i + 2] - b[i + 2], a[i + 3] - b[i + 3]);
            s0 += d0 * d0;
            s1 += d1 * d1;
            s2 += d2 * d2;
            s3 += d3 * d3;
            i += 4;
        }
        while i < n {
            let d = a[i] - b[i];
            s0 += d * d;
            i += 1;
        }
        s0 + s1 + s2 + s3
    }

    pub fn dot(a: &[f32], b: &[f32]) -> f32 {
        let n = a.len().min(b.len());
        let (mut s0, mut s1, mut s2, mut s3) = (0.0f32, 0.0f32, 0.0f32, 0.0f32);
        let mut i = 0;
        while i + 4 <= n {
            s0 += a[i] * b[i];
            s1 += a[i + 1] * b[i + 1];
            s2 += a[i + 2] * b[i + 2];
            s3 += a[i + 3] * b[i + 3];
            i += 4;
        }
        while i < n {
            s0 += a[i] * b[i];
            i += 1;
        }
        s0 + s1 + s2 + s3
    }
}

#[inline]
fn rms(frame: &[f32]) -> f32 {
    (kernels::dot(frame, frame) / frame.len() as f32).sqrt()
}

#[inline]
fn lag_range(len: usize, half: usize, sr: f32, min_hz: f32, max_hz: f32) -> Option<(usize, usize)> {
    if len < 8 || sr <= 0.0 || min_hz <= 0.0 || max_hz <= 0.0 {
        return None;
    }
    let max_lag = (half - 1).min((sr / min_hz) as usize).min(MAX_LAG);
    let min_lag = ((sr / max_hz) as usize).max(2);
    if max_lag <= min_lag {
        None
    } else {
        Some((min_lag, max_lag))
    }
}

/// YIN (de Cheveigne and Kawahara, 2002), the same steps as `frontend/js/pitch.js`.
#[no_mangle]
pub extern "C" fn detect_yin(len: u32, sample_rate: f32, min_hz: f32, max_hz: f32, threshold: f32, min_rms: f32) -> f32 {
    let len = (len as usize).min(MAX_FRAME);
    let frame = unsafe { core::slice::from_raw_parts(addr_of!(FRAME) as *const f32, len) };
    let cmnd = unsafe { core::slice::from_raw_parts_mut(addr_of_mut!(SCRATCH) as *mut f32, MAX_LAG + 2) };
    if len < 8 || rms(frame) < min_rms {
        return 0.0;
    }
    let half = len >> 1;
    let Some((min_lag, max_lag)) = lag_range(len, half, sample_rate, min_hz, max_hz) else {
        return 0.0;
    };

    let head = &frame[..half];
    cmnd[0] = 1.0;
    let mut running = 0.0f64;
    for tau in 1..=max_lag {
        let d = kernels::sqdiff(head, &frame[tau..tau + half]);
        running += d as f64;
        cmnd[tau] = if running > 0.0 { ((d as f64 * tau as f64) / running) as f32 } else { 1.0 };
    }

    let mut tau = 0usize;
    let mut t = min_lag;
    while t <= max_lag {
        if cmnd[t] < threshold {
            while t < max_lag && cmnd[t + 1] < cmnd[t] {
                t += 1;
            }
            tau = t;
            break;
        }
        t += 1;
    }
    if tau == 0 {
        return 0.0;
    }

    let mut better = tau as f32;
    if tau > 1 && tau < max_lag {
        let (a, b, c) = (cmnd[tau - 1], cmnd[tau], cmnd[tau + 1]);
        let denom = a - 2.0 * b + c;
        if denom != 0.0 {
            better = tau as f32 + (a - c) / (2.0 * denom);
        }
    }
    let hz = sample_rate / better;
    if hz < min_hz || hz > max_hz {
        return 0.0;
    }
    unsafe { CLARITY = 1.0 - cmnd[tau] };
    hz
}

/// McLeod pitch method (McLeod and Wyvill, 2005): normalised square difference function, pick the first key
/// maximum within `k` (about 0.9) of the highest one, parabolic interpolation. `min_clarity` is the lowest
/// NSDF peak height accepted as a pitch (about 0.6).
#[no_mangle]
pub extern "C" fn detect_mpm(len: u32, sample_rate: f32, min_hz: f32, max_hz: f32, k: f32, min_clarity: f32, min_rms: f32) -> f32 {
    let n = (len as usize).min(MAX_FRAME);
    let frame = unsafe { core::slice::from_raw_parts(addr_of!(FRAME) as *const f32, n) };
    let nsdf = unsafe { core::slice::from_raw_parts_mut(addr_of_mut!(SCRATCH) as *mut f32, MAX_LAG + 2) };
    if n < 8 || rms(frame) < min_rms {
        return 0.0;
    }
    let Some((min_lag, max_lag)) = lag_range(n, n >> 1, sample_rate, min_hz, max_hz) else {
        return 0.0;
    };

    // n'(tau) = 2 r'(tau) / m'(tau); m' is updated incrementally as the overlap shrinks.
    let mut m = 2.0 * kernels::dot(frame, frame) as f64;
    nsdf[0] = 1.0;
    for tau in 1..=max_lag {
        let lead = frame[tau - 1] as f64;
        let tail = frame[n - tau] as f64;
        m -= lead * lead + tail * tail;
        let r = kernels::dot(&frame[..n - tau], &frame[tau..]) as f64;
        nsdf[tau] = if m > 1e-12 { (2.0 * r / m) as f32 } else { 0.0 };
    }

    // Key maxima: the highest point of every positive region after the first dip below zero.
    let mut peaks = [(0usize, 0.0f32); 64];
    let mut count = 0usize;
    let mut tau = 1usize;
    while tau <= max_lag && nsdf[tau] > 0.0 {
        tau += 1; // the lobe around lag 0
    }
    while tau <= max_lag && count < peaks.len() {
        while tau <= max_lag && nsdf[tau] <= 0.0 {
            tau += 1;
        }
        if tau > max_lag {
            break;
        }
        let (mut at, mut best) = (tau, nsdf[tau]);
        while tau <= max_lag && nsdf[tau] > 0.0 {
            if nsdf[tau] > best {
                best = nsdf[tau];
                at = tau;
            }
            tau += 1;
        }
        if at >= min_lag {
            peaks[count] = (at, best);
            count += 1;
        }
    }
    if count == 0 {
        return 0.0;
    }
    let highest = peaks[..count].iter().fold(0.0f32, |acc, p| acc.max(p.1));
    let Some(&(at, height)) = peaks[..count].iter().find(|p| p.1 >= k * highest) else {
        return 0.0;
    };
    if height < min_clarity {
        return 0.0;
    }

    let mut better = at as f32;
    let mut peak = height;
    if at > 1 && at < max_lag {
        let (a, b, c) = (nsdf[at - 1], nsdf[at], nsdf[at + 1]);
        let denom = a - 2.0 * b + c;
        if denom != 0.0 {
            let shift = 0.5 * (a - c) / denom;
            better = at as f32 + shift;
            peak = b - 0.25 * (a - c) * shift;
        }
    }
    let hz = sample_rate / better;
    if hz < min_hz || hz > max_hz {
        return 0.0;
    }
    unsafe { CLARITY = peak.min(1.0) };
    hz
}
