import math
import numpy as np
from scipy import ndimage
from autoscript_tem_microscope_client.enumerations import CameraType

SKILL = {
    'name': 'tem_autofocus',
    'task': 'tem_autofocus',
    'instrument': 'TEM',
    'description': 'Objective focus at about 190 kx from the minimum of high-pass image contrast variance versus defocus: coarse 0.5 um scan, 0.15 um scan, then 0.05 um scan with two-frame covariance and a parabola fit. Restores the starting defocus and raises if a frame is dark or the minimum is not bracketed.',
    'parameters': {},
}

UM = 1e-6


def run(microscope, **params):
    m = microscope
    screen = m.detectors.screen
    if 'RETRACT' not in str(screen.position).upper():
        screen.retract()
    foc = m.optics.focusing.tem
    start = float(foc.defocus)

    def frame(exposure):
        img = m.acquisition.acquire_camera_image(CameraType.BM_CETA, 512, exposure)
        d = np.asarray(img.data, dtype=np.float64)
        bg = ndimage.gaussian_filter(d, 16.0)
        mean = float(d.mean())
        lit = float(np.mean(bg > 0.3 * np.percentile(bg, 90)))
        return d, bg, mean, lit

    # Check the light first (192 kx table value is about 1600 counts at 0.2 s).
    d0, bg0, mean0, lit0 = frame(0.2)
    if mean0 < 20.0 or lit0 < 0.9:
        raise RuntimeError('frame not lit: mean %.1f, lit fraction %.2f' % (mean0, lit0))
    exposure = 0.2 * min(5.0, max(1.0, 800.0 / mean0))
    ref = mean0
    if exposure > 0.21:
        ref = frame(exposure)[2]
        if ref < 20.0:
            raise RuntimeError('frame not lit at longer exposure')

    def measure(x_um, n):
        # n = 1: variance of one frame; n = 2: covariance of two frames (shot noise cancels).
        foc.defocus = float(x_um * UM)
        hs = []
        for k in range(n):
            d, bg, mean, lit = frame(exposure)
            if mean < 0.5 * ref or lit < 0.9:
                raise RuntimeError('frame not lit at defocus %.2f um' % x_um)
            h = (d - bg) / mean
            hs.append(h - h.mean())
        return float(np.mean(hs[0] * hs[-1]))

    def search():
        s = start / UM
        if abs(s) <= 7.0:
            lo, hi = min(s, 0.0) - 4.0, max(s, 0.0) + 4.0
        else:
            lo, hi = s - 4.0, s + 4.0
        xs = np.arange(lo, hi + 0.25, 0.5)
        ys = np.array([measure(x, 1) for x in xs])
        i = int(np.argmin(ys))
        if i == 0 or i == len(xs) - 1:
            raise RuntimeError('coarse contrast minimum at the window edge')
        if min(ys[:i].max(), ys[i + 1:].max()) - ys[i] < 0.05 * ys[i]:
            raise RuntimeError('coarse contrast curve does not rise on both sides')

        xm = xs[i] + 0.15 * np.arange(-4, 5)
        ym = np.array([measure(x, 1) for x in xm])
        j = int(np.argmin(ym))
        if j == 0 or j == len(xm) - 1:
            raise RuntimeError('medium contrast minimum at the window edge')
        den = ym[j - 1] - 2.0 * ym[j] + ym[j + 1]
        if den <= 0.0:
            raise RuntimeError('medium contrast curve has no curvature')
        c = xm[j] + 0.075 * (ym[j - 1] - ym[j + 1]) / den

        t = 0.05 * np.arange(-3, 4)
        yf = np.array([measure(c + x, 2) for x in t])
        a, b, c0 = np.polyfit(t, yf, 2)
        if a <= 0.0:
            raise RuntimeError('fine contrast curve has no minimum')
        v = -b / (2.0 * a)
        resid = np.polyval([a, b, c0], t) - yf
        rms = math.sqrt(float(np.sum(resid ** 2)) / 4.0)
        if abs(v) > 0.125:
            raise RuntimeError('fine minimum outside the scan window')
        if a * 0.15 ** 2 < 2.0 * rms:
            raise RuntimeError('fine contrast curve too flat or noisy for 50 nm')
        return c + v

    try:
        best = search()
    except Exception:
        foc.defocus = start
        raise

    target = float(best * UM)
    foc.defocus = target
    back = float(foc.defocus)
    if abs(back - target) > 2e-8:
        foc.defocus = start
        raise RuntimeError('defocus readback differs from the value set')
    return {'defocus': back, 'start_defocus': start, 'exposure': exposure}
