# Operator guide

1. Open the studio viewer.
2. Press **Check printer**. You should see a live or blocked connection. That check does not start a print.
3. After you print something yourself in Bambu Studio, choose the version in **How did this print turn out?** and save a rating.
4. If you retry the same save, use the same submission id. A second physical copy needs a new occurrence id.
5. Camera capture stays off until a Home Assistant camera entity for the H2D is named in the local credentials file.
6. Do not treat slicer verification or a live connection as a successful print.

Command line:

```powershell
.\.venv\Scripts\python.exe -m studio.cli observe capabilities
.\.venv\Scripts\python.exe -m studio.cli observe status
.\.venv\Scripts\python.exe -m studio.cli hardware capabilities
```

`observe start` and `observe stop` only describe the local observer. They do not control the printer.
