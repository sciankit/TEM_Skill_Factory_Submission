# Techniques that have worked, for any task

**Check the light first.** Before using a frame, compare its mean with the table in the instrument page and measure the
lit fraction. Do this after every change of magnification, intensity or height. Most failures so far began with a
dark frame whose noise was treated as a signal.

**Centre the beam.** Go to about 3 kx with the compact disc. Take the disc's centroid, make two small beam shifts (x, then
y), and solve the 2 x 2 response for the shift that centres it. Repeat once with the beam spread. Centre again after a
large height change.

**Find focus.** Contrast (standard deviation over mean, after removing slow background) of a thin specimen is lowest at
focus and rises on both sides. Work at about 190 kx on a lit frame. Scan coarse to fine, starting each window from a
known point such as defocus 0, not from wherever the last run ended. Fit a parabola to the three points around the
minimum. At 22 kx noise and hole rims hide the minimum.

**Is the minimum real?** Accept it only if every frame in the scan was lit, it is not at the edge of the window, and the
curve rises clearly on both sides. Otherwise restore the starting value and raise.

**Find height.** Set defocus to 0 and scan stage z for the same contrast minimum: wide steps at about 7 kx over the whole
possible range, then narrow steps at high magnification.

**Beat shot noise.** The covariance of two frames of the same field keeps the specimen signal and cancels the noise.
Averaging three or four short frames does the same for detection.

**Measure a shift.** Divide by a flat field, or match particle positions, before correlating. Calibrate the image
direction and scale with two small known moves. Use the image, not the stage readout, as the ruler.

**Find small particles.** Average frames, divide by a wide Gaussian blur, take the strongest scale-normalised Laplacian
of Gaussian over the expected sizes, and compare it with the local noise (median and MAD in blocks). Work in focus:
defocus fringes look like particles.

**Prefer a signed measurement.** An image shift under a known tilt or focus change gives direction and distance. A minimum
search gives neither until it is bracketed.

**Work out the precision first.** Turn the tolerance into the smallest change the skill must see, and compare that with
the scatter of one reading. If two different errors change the image in the same way, no analysis can separate them.

**Test that a control does something.** Read a parameter, write it, and check that the image changed before building a
method on it.
