# AutoScript calls on this microscope (m = microscope)

- Imports: `from autoscript_tem_microscope_client.enumerations import CameraType, FocusMethod, OpticalMode, DetectorType,
  ImageSize, ApertureMechanismType`; `from autoscript_tem_microscope_client.structures import StagePosition, Point`.
- Image: `img = m.acquisition.acquire_camera_image(CameraType.BM_CETA, 512, 0.2)` (512 or 1024 px, exposure in s).
  `img.data` is a 2-D array; `img.metadata.binary_result.pixel_size.x` is metres per pixel.
- The camera sees the beam only with the screen out: `m.detectors.screen.position`, `.retract()`, `.insert()`.
- Stage: `m.specimen.stage.position` (.x .y .z in m, .a .b in rad);
  `m.specimen.stage.absolute_move(StagePosition(x=..., y=...))` or `StagePosition(z=...)`.
- Magnification: `m.optics.magnification.value = v`, with v from `m.optics.magnification.available_values` (each has
  `.nominal` and `.objective_lens_mode`).
- Focus: `m.optics.focusing.tem.defocus` in m (-1e-6 is 1 um underfocus).
- Beam: `m.optics.intensity` (C2 lens, 0 to 1); `m.optics.deflectors.beam_shift`, `.image_shift` (Point, m) and
  `.beam_tilt` (Point, rad).
- Aperture: `c2 = m.optics.aperture_mechanisms.C2`; `c2.position` (Point, m). The C2 aperture cannot be retracted.
- STEM: `m.optics.optical_mode = OpticalMode.STEM`;
  `m.acquisition.acquire_stem_image(DetectorType.HAADF, ImageSize.PRESET_512, dwell)`; `m.optics.scan_field_of_view` (m).
- Alignment parameters: `m.optics.alignments.get_available_parameters()` lists element and parameter names;
  `read_parameter(p)` and `write_parameter(p, value)`. A real Talos refuses these without a development licence.

# Vendor auto-functions (`m.auto_functions`)

- They can return normally without having done anything. Read the setting back and take a frame afterwards.
- `run_beam_tilt_auto_focus(RunBeamTiltAutoFocusSettings(camera_detector=CameraType.BM_CETA,
  focus_method=FocusMethod.STAGE_Z, maximum_iterations=6))` raises "no specimen contrast" on a dark frame and does not
  converge from tens of um away.
- `run_aperture_centering(RunApertureCenteringSettings(aperture_mechanism_type=ApertureMechanismType.C2,
  maximum_iterations=10))` takes about 1 s and stops when the beam no longer walks with intensity.
- Also present: `run_beam_centering`, `run_rotation_center_alignment`, `run_objective_auto_stigmator`.

# Time

- A 512 px frame at 0.2 s takes about 1 s, a 1024 px frame at 1 s about 5 s or more, a stage move under 1 s.
