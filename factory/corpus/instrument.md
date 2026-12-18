# The microscope (digital twin of a Talos F200X), as a skill can observe it

| Magnification | Pixel at 1024 px | Field | Mean at 0.2 s, beam spread |
|---|---|---|---|
| 3 kx | 19 nm | 19 um | |
| 7 kx | 8 nm | 8 um | |
| 22 kx | 2.6 nm | 2.7 um | 15,700 |
| 94 kx | 0.63 nm | 0.64 um | about 200 |
| 192 kx | 0.30 nm | 0.31 um | 1,600 at intensity 0.5071 |

- **Beam.** Intensity 0.4571 gives a compact disc about 0.57 um in radius at 22 kx; 0.5571 fills a 22 kx frame. When the
  column is misaligned the disc sits 1-2 um off axis, so at high magnification it can miss the camera altogether.
  A frame with a mean of a few counts has no beam in it.
- **Camera.** A fixed pattern stays on the camera when the specimen moves. Cross-correlating two raw frames after a
  stage move therefore returns a zero shift.
- **Stage.** The readout repeats what was asked. The specimen moves somewhat less, by a different amount each time, and
  the differences add up. Stage x moves the image mainly along rows and stage y along columns, with a mirror.
- **Focus.** With the specimen at eucentric height, focus is near defocus 0, and a height error appears as the same
  amount of defocus.
- **Height.** After a specimen change the height can be wrong by tens of um in either direction. The stage z readout does
  not show it.
- **Drift.** A few nm over a minute.
- **Specimens.** Gold on holey carbon: dark particles a few pixels wide at 22 kx; holes are bright and their rims look
  like particles. MgO, gold and ZnO powder: cubes, spheres and needles of mixed size.
