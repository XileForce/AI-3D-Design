# Track 8A research — physical manufacturing intelligence

This note records sources used to design Track 8A. It does not claim that any cited model has been validated on this H2D or on the user's photographs.

## What kind of evidence each source actually is

| Source kind | What it can support | What it cannot support |
|---|---|---|
| In-process printer camera | Layerwise detection while a job is running | A phone photo of a finished part on a desk |
| Controlled inspection photo | A labeled defect under repeatable light and scale | An unlabeled snapshot with no scale |
| Synthetic render | Geometry and viewpoint experiments | A physical measurement |
| Slicer report | Estimated time, estimated filament, toolpath checks | A successful physical print |
| One user's note | That person's observation of that attempt | A calibrated probability for the next part |

Track 8A stores these as separate evidence classes. A slicer checkpoint cannot increment a physical-success count.

## Defects and process monitoring

Oleff, Gebhardt, and Grebhardt reviewed 221 publications on in-situ monitoring for material-extrusion additive manufacturing. Their defect table connects bubbles and bulges with moisture, incorrect bead position with unsupported overhangs and motion error, stringing with temperature and retraction, underfill with clogs and process settings, and warping with thermal gradients.

- Oleff A, Gebhardt A, Grebhardt A. Process monitoring for material extrusion additive manufacturing: a state-of-the-art review. *Progress in Additive Manufacturing*. 2021. https://doi.org/10.1007/s40964-021-00192-4

That review is about sensors during the process. It is useful as a cause checklist. It is not a trained inspector for post-print photographs.

Two public image sets show the same limit from the other direction:

- Real-time stringing detection, with 5,342 in-process images and a Zenodo release. *Journal of Manufacturing and Materials Processing*. 2025. https://doi.org/10.3390/jmmp9030074 and dataset https://doi.org/10.5281/zenodo.14711320
- A PLA/ABS layerwise set for warping, stringing, and cracking, collected with a Raspberry Pi camera on a delta printer. https://doi.org/10.5281/zenodo.19200471

Both are in-process, fixed-camera datasets. A model trained on them is not automatically valid for a handheld photo of a finished H2D part. Licenses are whatever each Zenodo record states; this track does not copy the images into the repository.

## Industrial anomaly detection is a different problem

These methods are strong on controlled industrial surfaces and weak as an untested FFF diagnosis:

| Method | Reference | Why it is not Track 8B yet |
|---|---|---|
| MVTec AD | Bergmann et al., CVPR 2019. https://doi.org/10.1109/CVPR.2019.00982 | Factory objects and textures, not desktop photos of prints. The dataset license is non-commercial. |
| PaDiM | Defard et al., arXiv:2011.08785. https://arxiv.org/abs/2011.08785 | Patch features need a normal-image set and a calibrated threshold. |
| PatchCore | Roth et al., arXiv:2106.08265. https://arxiv.org/abs/2106.08265 | Memory-bank anomaly scores are not a named FFF defect and are not a probability. |
| CLIP | Radford et al., arXiv:2103.00020. https://arxiv.org/abs/2103.00020 | General image-text embeddings. No H2D defect calibration. |
| DINOv2 | Oquab et al., arXiv:2304.07193. https://arxiv.org/abs/2304.07193 | Useful future features. Not a defect labeler by themselves. |

Track 8A therefore defines a vision adapter and stores human annotations. It does not load those weights and it does not download them.

## Dimensional error, anisotropy, and moisture

Signed error in this track is measured minus nominal. A single peg and socket can show which side of a joint moved. That is not a global XY compensation. One joint is one joint.

Published FFF work already treats strength as direction-dependent. Ahn, Montero, Odell, Roundy, and Wright measured anisotropic properties of fused-deposition ABS (*Rapid Prototyping Journal*, 2002, https://doi.org/10.1108/13552540210441166). Track 8A may record a broken layer. It does not certify load, fatigue, or safety.

Moisture remains one candidate among others for bubbles, rough beads, and stringing, following the Oleff review. The diagnostic text does not assign a percentage to moisture.

## How later learning should update

The store is built so a later track can aggregate without pretending the sample is larger than it is:

- Repeated caliper readings on one part are one attempt. The attempt contributes one median.
- Independent designs are counted from geometry identities, not from measurement rows.
- A recommendation states the attempt count, the geometry count, and that the records are whatever the user chose to save.
- Hierarchical shrinkage is the right later tool when several materials share a little data. Gelman and Hill, *Data Analysis Using Regression and Multilevel/Hierarchical Models* (Cambridge, 2007), is the methodological reference. Track 8A does not fit that model.
- Causal claims need a contrast that is not confounded. Hernán and Robins, *Causal Inference: What If* (2020), https://www.hsph.harvard.edu/miguel-hernan/causal-inference-book/ . If ironing and speed change together, the comparison records both changes and assigns no single cause.
- Active learning is a way to ask for the next useful photo, not a reason to demand a photo after a good print. Settles, *Active Learning Literature Survey*, University of Wisconsin TR 1648, 2009. https://burrsettles.com/pub/settles.activelearning.pdf
- Designed experiments belong in a later opt-in coupon track. Fisher, *The Design of Experiments*, is the classical reference. Track 8A does not change a calibration profile to run one.

## Implementation choice for this track

Keep photographs and history on the workstation. Use SQLite for the relations and JSON for export. Use deterministic text rules and explicit measurements for advice. Leave model weights, printer commands, and calibration writes out.
