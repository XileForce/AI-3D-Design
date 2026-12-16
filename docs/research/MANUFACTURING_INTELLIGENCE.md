# Manufacturing intelligence research notes

Retrieved 16 December 2026 (America/Los_Angeles) for Track 7. These notes are evidence, not slicer settings. A finding is directional unless the source and the H2D process match closely enough to transfer a number. They do not.

No paid API was used. Project geometry and printer credentials were not sent with these lookups.

## How to read a claim

| Class | Meaning |
| --- | --- |
| Established finding | Repeated across sources, still not a universal setpoint |
| Engineering heuristic | Used by this studio or a manufacturer, not a controlled result on this part |
| Explicit user preference | A locked setting or a request |
| Unvalidated hypothesis | A proposal that has not been printed here |

A manufacturer tensile number is the strength of that datasheet's specimen, not of an arbitrary printed component.

## Sources read for this track

### Ahmad, Wong and Nik Ghazali, 2022

- Source: [A systematic review of fused deposition modeling process parameters](https://www.oaepublish.com/articles/ss.2022.08), Soft Science 2022;2:11, published 12 July 2022.
- Material and process: a review of desktop FDM studies, largely PLA and ABS, on printers other than the H2D.
- What it supports: layer thickness, orientation, infill, temperature and speed all move strength and surface quality, and the studies disagree on a single optimum.
- H2D applicability: directional only. Do not copy a reviewed optimum into a Bambu profile.
- Limitation: the page retrieved here is the review and its bibliography, not a new experiment.

### Optimization of process parameters and materials selection in FDM

- Source named by the track: [https://doi.org/10.1002/app.70695](https://doi.org/10.1002/app.70695).
- This session did not retrieve the full text. It is not used as a quantitative source.

### Nath, Olson, Mahadevan and Lee, 2020

- Source: [NIST publication page](https://www.nist.gov/publications/optimization-fused-filament-fabrication-process-parameters-under-uncertainty-maximize), Additive Manufacturing volume 35, published 9 June 2020. DOI 10.1016/j.addma.2020.101331.
- What the abstract supports: extrusion temperature, extrusion velocity and layer thickness can be optimized for geometry accuracy when a thermo-mechanical model is calibrated against experiments and the uncertainty is kept in the optimization.
- H2D applicability: methodological. The abstract does not publish an H2D setpoint. Ordinary optimization in this studio leaves temperature and speed locked.
- Limitation: the full paper PDF was not re-read in this session. Physical experiments in that paper are not this printer.

### Braconnier, Tucker and others, 2019

- Source named by the track: [https://doi.org/10.1016/j.addma.2019.100924](https://doi.org/10.1016/j.addma.2019.100924).
- Full text was not retrieved in this session. No correlation coefficient from that paper is used.

### Gkartzou, Kontiza, Zafeiris, Mantzavinou and Charitidis, 2023

- Source: [PMC10744508](https://pmc.ncbi.nlm.nih.gov/articles/PMC10744508/), Materials 2023, 16(24):7530, published 6 December 2023. DOI 10.3390/ma16247530.
- Material and process: a methodological framework for strand stability and functional performance, including dimensional deviation and electrical resistance. The retrieved summary says strand height affected both deviation and resistivity.
- H2D applicability: methodological. The quantitative deviations are not transferred to PLA or PETG on the H2D.
- Limitation: this session used the article summary and headings, not every table.

### NOMAD and DMulti-MADS

- Source: [NOMAD 4 introduction](https://nomad-4-user-guide.readthedocs.io/en/latest/Introduction.html), retrieved 16 December 2026. NOMAD is a C++ Mesh Adaptive Direct Search solver for constrained black-box problems. It also implements DMulti-MADS for multiple objectives.
- Why it is not a dependency: the production path would have to ship a native solver and a black-box wrapper around Bambu Studio. The installed slicer is already an expensive, failing, conditional evaluator. A small deterministic search with explicit constraints is enough until a workstation benchmark says otherwise.
- The studio's adaptive search is not NOMAD and is not DMulti-MADS.

### Daulton, Balandat and Bakshy, 2021

- Source: [arXiv:2105.08195](https://arxiv.org/abs/2105.08195), submitted 17 May 2021, revised 26 October 2021, NeurIPS 2021. qNEHVI / NEHVI for parallel Bayesian optimization of noisy objectives.
- What it supports: noisy multi-objective observations need a model of the uncertainty. A deterministic slicer result is not that kind of observation.
- Why BoTorch is not a dependency: the paper's code is BoTorch, which brings PyTorch. The production optimizer does not import it. The benchmark includes a small NumPy one-hot surrogate instead, and it is labeled as that surrogate.

### Deb, NSGA-II

- Source named by the track: [https://doi.org/10.1109/4235.996017](https://doi.org/10.1109/4235.996017).
- The challenger in `studio/optimizer/challengers.py` is a small constrained evolutionary loop inspired by NSGA-II. It is not the published implementation, and the synthetic results below do not justify promoting it.

### BoTorch mixed variables

- Source named by the track: [BoTorch optimization docs](https://botorch.readthedocs.io/en/stable/optim.html).
- Not imported. Categories in the NumPy challenger are one-hot encoded so an index is not treated as a magnitude.

### NIST engineering statistics handbook

- Source: [https://www.itl.nist.gov/div898/handbook/](https://www.itl.nist.gov/div898/handbook/).
- Used as a reminder that a median and a range are safer than a mean on a handful of prints, and that an observed association is not a designed experiment. Individual handbook sections were not copied into the optimizer as formulas.

### Bambu Studio source and wiki

- Upstream: [https://github.com/bambulab/BambuStudio](https://github.com/bambulab/BambuStudio). Useful for names of settings. It does not prove that Bambu Studio 02.09.02.65 accepts a setting.
- The guessed wiki URL `https://wiki.bambulab.com/en/filament-acc/filament/petg-hf` returned 404 on 16 December 2026. No setting was taken from that missing page.

### Bambu PETG HF technical data sheet

- Source: [Bambu PETG HF TDS V1.0](https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf), retrieved 16 December 2026.
- Material: Bambu PETG HF, 1.75 mm. Specimen conditions in the sheet: 255 °C nozzle, 70 °C bed, 200 mm/s, 100% infill, annealed and dried at 75 °C for 8 h.
- Reported specimen tensile strength: 34 ± 4 MPa in XY and 23 ± 4 MPa in Z (ISO 527). The sheet says these values are for reference and comparison and depend on the printer, the model and the parameters.
- Other reported guidance, only for this variant: nozzle 230–260 °C, bed 65–75 °C, fan on, speed under 300 mm/s, drying 65 °C for 8 h in a blast oven, support material "Support for PETG", overhang "~ 70°", bridge "~ 30 mm". The sheet does not say whether 70° is from horizontal or from vertical, so it is not converted into the studio's overhang threshold.
- H2D applicability: quantitative for this exact filament when the spool is identified as Bambu PETG HF. Not transferable to Generic PETG. Ordinary optimization does not write these temperatures over a calibration.

### Local H2D guidelines

- `printer/DESIGN_GUIDELINES.md` and the installed profile notes. Machine caps used as hardware restrictions: nozzle 350 °C, bed 120 °C, chamber 65 °C. Fiber-filled profiles that require HRC 40 need a hardened nozzle. These are studio engineering constraints, not a new experiment.

## What the optimizer is allowed to do with this

- Explain a recommendation and record the source.
- Refuse to copy Bambu PETG HF numbers onto an unidentified PETG spool.
- Keep a hardware temperature cap above any calibration or datasheet.
- Keep an applicable flow calibration above generic manufacturer flow guidance.
- Leave temperature, flow, pressure advance, shrinkage and volumetric limits locked during ordinary search.
- Label a stair-step number as a geometric proxy and a layer-direction note as not a strength prediction.

## Maintenance

New web-derived settings land as `review_status: unverified` and do not change a print. See `docs/KNOWLEDGE_MAINTENANCE.md`.
