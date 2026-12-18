"""raster_count: one 20 kx frame covers the 2 x 2 um region. Frames are averaged until the count stops changing (4, 8,
then 16 frames), because single frames carry enough shot noise to add false particles. Each average is flat-fielded,
filtered with a scale-normalised LoG for dark Au blobs, and thresholded in units of a locally measured robust noise
(block median and MAD). Blobs inside the region square are counted."""
import numpy as np
from scipy import ndimage as ndi
from autoscript_tem_microscope_client.enumerations import CameraType
from autoscript_tem_microscope_client.structures import StagePosition, Point

SKILL = {"name": "raster_count", "task": "raster_count", "instrument": "TEM",
         "description": "Count Au particles in a ~2x2 um stage region from a 20 kx frame averaged until the count is "
                        "stable, using LoG blobs and a local noise threshold.",
         "parameters": {"region_nm": "[x0, y0, x1, y1] stage coordinates in nm"}}


def _count(im, ps, region_nm, k=4.5, b=64):
    x0, y0, x1, y1 = [float(v) for v in region_nm]
    flat = im / np.maximum(ndi.gaussian_filter(im, 40), 1e-9)
    r = np.max([s * s * ndi.gaussian_laplace(flat, s) for s in (1.5, 2, 3, 4, 6)], axis=0)
    h, w = (r.shape[0] // b) * b, (r.shape[1] // b) * b
    rb = r[:h, :w].reshape(h // b, b, w // b, b)
    med = np.median(rb, axis=(1, 3))
    mad = 1.4826 * np.median(np.abs(rb - med[:, None, :, None]), axis=(1, 3))
    zm = lambda a: ndi.zoom(a, (r.shape[0] / a.shape[0], r.shape[1] / a.shape[1]), order=1, mode="nearest")
    z = (r - zm(med)) / np.maximum(zm(mad), 1e-12)
    pk = np.argwhere((z == ndi.maximum_filter(z, size=7)) & (z > k))
    c = (np.array(im.shape) - 1) / 2.0
    half = np.array([0.5 * (x1 - x0), 0.5 * (y1 - y0)]) / ps
    return int(np.sum(np.all(np.abs(pk - c) <= half, axis=1)))


def run(m, region_nm, exposure=1.0, stable=0.05):
    x0, y0, x1, y1 = [float(v) for v in region_nm]
    i0 = m.optics.intensity
    m.detectors.screen.retract()
    m.optics.deflectors.image_shift = Point(0, 0)
    m.specimen.stage.absolute_move(StagePosition(x=(x0 + x1) / 2e9, y=(y0 + y1) / 2e9))
    for c2 in (0.5571, 0.6571, 0.7571):                    # absolute intensities; the first that lights the frame
        m.optics.intensity = c2
        img = m.acquisition.acquire_camera_image(CameraType.BM_CETA, 1024, exposure)
        im = img.data.astype(float)
        if np.mean(im > 0.3 * np.percentile(im, 99)) > 0.95:
            break
    ps = img.metadata.binary_result.pixel_size.x * 1e9
    frames, last = [im], None
    try:
        for n in (4, 8, 16):                               # average more frames until the count stops changing
            while len(frames) < n:
                frames.append(m.acquisition.acquire_camera_image(CameraType.BM_CETA, 1024, exposure).data.astype(float))
            c = _count(np.mean(frames, axis=0), ps, region_nm)
            if last is not None and abs(c - last) <= stable * max(c, 1):
                break
            last = c
    finally:
        m.optics.intensity = i0
    return {"count": c}
