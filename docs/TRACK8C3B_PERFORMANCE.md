# Track 8C.3B performance

Cloud environment: 4 logical CPUs, about 16 GB RAM, Windows Server 2022, CPython 3.12.

Measured characteristics:

- Most Track 7 families have 135–540 candidate configurations. `large_conditional` has 3,240.
- Sealed problem construction is about 7–14 ms on small domains and about 0.34 s on `large_conditional`.
- Adapter execution at budget 8 is typically 10–20 ms on small domains. Cost-aware pairwise and AMS can approach 1 s on the large conditional domain.
- Development and confirmation campaigns used 3 worker processes and reused immutable sealed problem tables within each instance.
- Registry construction is cached per process and invalidated when adapter sources change.

The 3,000-instance development campaign completed in about 6 minutes. The 6,000-instance confirmation campaign completed in about 10 minutes.
