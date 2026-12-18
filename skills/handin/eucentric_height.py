"""Eucentric height: centre the beam at ~3 kx, coarse contrast-vs-Z scan at ~7 kx, re-centre the beam at the coarse Z,
then contrast-minimum passes at 100 kx (least contrast at defocus 0, defocus tracks the Z error 1:1).
The 100 kx contrast is the covariance of two consecutive frames (shot noise cancels). The last pass (2 um, 0.25 um steps)
fits a quadratic only to samples within +-0.6 um of the minimum: the curve is a narrow bowl with flat shoulders, so a
global parabola is biased."""
import math
import numpy as np
from scipy import ndimage
from autoscript_tem_microscope_client.enumerations import CameraType
from autoscript_tem_microscope_client.structures import StagePosition, Point

SKILL = {"name": "eucentric_height", "task": "eucentric_height", "instrument": "TEM",
         "description": "Centre the beam, coarse Z scan at low mag, then set stage Z by the noise-free contrast minimum at 100 kx.",
         "parameters": {}}

INTENSITY = 0.5571                                     # probe: beam spread over ~98% of the 100 kx frame
SMALL = 0.4571                                         # probe: compact disc


def _frame(m, n=512):
    return m.acquisition.acquire_camera_image(CameraType.BM_CETA, n, 0.2)


def _beam(m):                                          # beam centroid (m) relative to the frame centre
    img = _frame(m)
    sm = ndimage.gaussian_filter(img.data.astype(float), 2)
    bg, hi = float(np.median(sm)), float(sm.max())
    if hi - bg < 20:
        raise RuntimeError("no beam on the camera at low magnification")
    r, c = ndimage.center_of_mass(np.clip(sm - 0.5 * (bg + hi), 0, None))
    p, n = img.metadata.binary_result.pixel_size.x, sm.shape[0]
    return np.array([(c - (n - 1) / 2) * p, (r - (n - 1) / 2) * p])


def _centre(m, a, b):
    dfl = m.optics.deflectors
    for it in (SMALL, SMALL, INTENSITY, INTENSITY):
        m.optics.intensity = it
        dfl.beam_shift = Point(x=float(b[0]), y=float(b[1]))
        b = b - np.linalg.solve(a, _beam(m))
    dfl.beam_shift = Point(x=float(b[0]), y=float(b[1]))
    return b


def _low_contrast(m):                                  # high-pass contrast inside the lit disc (low mag)
    im = _frame(m, 1024).data.astype(float)
    bl = ndimage.gaussian_filter(im, 4)
    bg, hi = float(np.median(bl)), float(bl.max())
    if hi - bg < 20:
        return np.inf
    mask = ndimage.binary_erosion(bl > 0.5 * (bg + hi), iterations=8)
    if mask.sum() < 500:
        return np.inf
    hp = ndimage.gaussian_filter(im, 1) - bl
    return hp[mask].std() / im[mask].mean()


def _contrast(m):                                      # specimen contrast without shot noise (two-frame covariance)
    a = _frame(m).data.astype(float)[64:-64, 64:-64]
    b = _frame(m).data.astype(float)[64:-64, 64:-64]
    sm = ndimage.gaussian_filter(a + b, 4)
    ma, mb = a.mean(), b.mean()
    if min(ma, mb) < 20 or (sm > 0.5 * np.median(sm)).mean() < 0.9:
        return np.inf
    ha = a - ndimage.gaussian_filter(a, 16)
    hb = b - ndimage.gaussian_filter(b, 16)
    return float((ha * hb).mean()) / (ma * mb)


def _scan(m, centre, span, steps, f, win=None):
    stage = m.specimen.stage
    zs = centre + np.linspace(-span / 2, span / 2, steps)
    cs = []
    for z in zs:
        stage.absolute_move(StagePosition(z=float(z)))
        cs.append(f(m))
    cs = np.array(cs)
    i = int(np.argmin(cs))
    if not np.isfinite(cs[i]):
        raise RuntimeError("no lit frame in the Z scan")
    centre = float(zs[i])
    ok = np.isfinite(cs)
    near = ok & (np.abs(zs - zs[i]) <= win) if win else ok
    if win and near.sum() >= 4:                        # quadratic only over the bowl around the minimum
        u = (zs[near] - zs[i]) * 1e6
        c2, c1, _ = np.polyfit(u, cs[near], 2)
        if c2 > 0:
            v = float(np.clip(-c1 / (2 * c2), u.min(), u.max()))
            centre = float(zs[i] + v * 1e-6)
    elif 0 < i < steps - 1 and ok[i - 1] and ok[i + 1]:
        y0, y1, y2 = cs[i - 1], cs[i], cs[i + 1]
        den = y0 - 2 * y1 + y2
        if den > 0:
            centre += 0.5 * (y0 - y2) / den * float(zs[1] - zs[0])
    return centre


def run(m):
    """On a failure, put back the beam shift, intensity and magnification, so the next task does not start blind."""
    dfl = m.optics.deflectors
    b0, i0, mag0 = Point(x=dfl.beam_shift.x, y=dfl.beam_shift.y), m.optics.intensity, m.optics.magnification.value
    try:
        return _run(m)
    except Exception:
        dfl.beam_shift, m.optics.intensity, m.optics.magnification.value = b0, i0, mag0
        raise


def _calibrate(m, b0, d):                              # beam-shift response: metres on the camera per metre of shift
    dfl = m.optics.deflectors
    dfl.beam_shift = Point(x=float(b0[0]), y=float(b0[1]))
    p0, cols = _beam(m), []
    try:
        for e in (np.array([d, 0.0]), np.array([0.0, d])):
            dfl.beam_shift = Point(x=float(b0[0] + e[0]), y=float(b0[1] + e[1]))
            cols.append((_beam(m) - p0) / d)
    finally:
        dfl.beam_shift = Point(x=float(b0[0]), y=float(b0[1]))
    return np.array(cols).T


def _run(m):
    if m.detectors.screen.position != "Retracted":
        m.detectors.screen.retract()
    m.optics.focusing.tem.defocus = 0.0
    mag0 = m.optics.magnification.value
    same = [v for v in m.optics.magnification.available_values
            if v.objective_lens_mode == mag0.objective_lens_mode]
    lo = min(same, key=lambda v: abs(math.log(v.nominal / 3000.0)))
    mid = min(same, key=lambda v: abs(math.log(v.nominal / 7000.0)))
    dfl = m.optics.deflectors
    m.optics.magnification.value = lo
    m.optics.intensity = SMALL
    b0 = np.array([dfl.beam_shift.x, dfl.beam_shift.y])
    try:
        a = _calibrate(m, b0, 0.3e-6)
    except RuntimeError:                               # the 0.3 um step moved the beam off the camera: a smaller one
        a = _calibrate(m, b0, 0.1e-6)
    b = _centre(m, a, b0)
    m.optics.magnification.value = mid
    m.optics.intensity = INTENSITY
    stage = m.specimen.stage
    z0 = stage.position.z
    centre = _scan(m, z0, 320e-6, 27, _low_contrast)
    stage.absolute_move(StagePosition(z=centre))
    m.optics.magnification.value = lo
    _centre(m, a, b)
    m.optics.intensity = INTENSITY
    m.optics.magnification.value = mag0
    centre = _scan(m, centre, 25e-6, 9, _contrast)
    centre = _scan(m, centre, 6e-6, 9, _contrast)
    centre = _scan(m, centre, 2e-6, 9, _contrast, win=0.6e-6)
    stage.absolute_move(StagePosition(z=centre))
    z1 = stage.position.z
    return {"z_m": z1, "dz_um": (z1 - z0) * 1e6}
