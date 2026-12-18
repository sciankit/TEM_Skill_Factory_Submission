"""TEM autofocus by the image-contrast minimum (thin Au/holey carbon specimen).

At Gaussian focus the phase contrast / Fresnel fringes vanish and the normalised image contrast is minimal; it
rises on both sides. The defocus readout offset is unknown, so focus is located from the images: coarse bracket
scan (+-4 um, re-centred if the minimum sits on an edge), then two finer scans with parabola fits."""
import numpy as np
from autoscript_tem_microscope_client.enumerations import CameraType

SKILL = {"name": "tem_autofocus", "task": "tem_autofocus", "instrument": "TEM",
         "description": "Bring the objective lens to Gaussian focus by minimising normalised image contrast "
                        "(coarse bracket + two refinement scans with parabola fits).",
         "parameters": {}}


def _contrast(m):
    im = m.acquisition.acquire_camera_image(CameraType.BM_CETA, 512, 0.2).data.astype(float)
    im = im[48:-48, 48:-48]
    mu = im.mean()
    if not np.isfinite(mu) or mu <= 0:
        raise RuntimeError("camera image empty/dark (mean=%r): beam not on camera" % mu)
    return float(im.std() / mu)


def _scan(m, f, zs):
    cs = []
    for z in zs:
        f.defocus = float(z)
        cs.append(_contrast(m))
    return np.array(cs)


def _vertex3(zs, cs, i):
    if 0 < i < len(zs) - 1:
        y0, y1, y2 = cs[i - 1], cs[i], cs[i + 1]
        den = y0 - 2 * y1 + y2
        if den > 0:
            dz = 0.5 * (y0 - y2) / den
            return float(zs[i] + np.clip(dz, -1, 1) * (zs[1] - zs[0]))
    return float(zs[i])


def run(m, **params):
    try:
        if m.detectors.screen.position == "Inserted":
            m.detectors.screen.retract()
    except Exception:
        pass
    f = m.optics.focusing.tem
    start = float(f.defocus)
    log = []

    # coarse bracket
    centre, half, n = start, 4.0e-6, 9
    for attempt in range(3):
        zs = centre + np.linspace(-half, half, n)
        cs = _scan(m, f, zs)
        log.append((zs.tolist(), cs.tolist()))
        if cs.max() / max(cs.min(), 1e-12) < 1.01:
            raise RuntimeError("contrast curve flat over +-4 um: cannot locate focus")
        i = int(np.argmin(cs))
        if 0 < i < n - 1:
            centre = _vertex3(zs, cs, i)
            break
        centre = float(zs[i] + (half if i == n - 1 else -half) * 0.75)
    else:
        f.defocus = start
        raise RuntimeError("contrast minimum not bracketed after 3 coarse scans")

    # middle refinement
    zs = centre + np.linspace(-0.8e-6, 0.8e-6, 7)
    cs = _scan(m, f, zs)
    log.append((zs.tolist(), cs.tolist()))
    centre = _vertex3(zs, cs, int(np.argmin(cs)))

    # fine refinement with least-squares parabola
    zs = centre + np.linspace(-0.2e-6, 0.2e-6, 7)
    cs = _scan(m, f, zs)
    log.append((zs.tolist(), cs.tolist()))
    i = int(np.argmin(cs))
    best = _vertex3(zs, cs, i)
    lo, hi = max(0, i - 2), min(len(zs), i + 3)
    if hi - lo >= 4:
        x = (zs[lo:hi] - zs[i]) * 1e6
        a, b, _ = np.polyfit(x, cs[lo:hi], 2)
        if a > 0:
            v = -b / (2 * a)
            if abs(v) <= 0.15:
                best = float(zs[i] + v * 1e-6)
    if abs(best - start) > 6e-6:
        f.defocus = start
        raise RuntimeError("focus estimate %.2f um from start: implausible" % ((best - start) * 1e6))
    f.defocus = best
    return {"defocus_m": best, "start_defocus_m": start, "change_m": best - start, "scans": log}
