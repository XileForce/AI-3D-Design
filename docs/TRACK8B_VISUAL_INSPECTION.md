# Visual inspection

Inspection has three local layers that do not load a model: image usability, a coarse frame-to-frame hash, and a hash distance from a reference. A fourth layer is reserved for a local multimodal model.

While this workstation is in use, that model is not loaded. Unusable images and deferred inference both return `INSUFFICIENT_EVIDENCE` and `requires_confirmation: true`. A camera frame cannot establish fit, strength, or a confirmed print success.

See `docs/research/TRACK8B_VISUAL_INSPECTION_RESEARCH.md`.
