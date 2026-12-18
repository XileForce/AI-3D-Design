# Hardware adaptation

`studio/inspection/hardware.py` reads the GPU name and total VRAM with `nvidia-smi` and does not load weights.

Bands are cpu-only, restricted (about 6–10 GB), moderate (about 10–14 GB), workstation (about 14–20 GB), and large. This machine is an RTX 5080 with 16303 MB, band `workstation`. That measurement is not a qualification of an RTX 5060. Lower-memory behavior is only the band function, not a physical 8 GB test.
