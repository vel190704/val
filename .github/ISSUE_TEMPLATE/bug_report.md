---
name: Bug report
about: Something broke or looks wrong while making a Short
title: "[bug] "
labels: bug
---

**What happened**
<!-- One or two sentences. What did you expect instead? -->

**Steps to reproduce**
1.
2.
3.

**Where**
- [ ] Docker (CPU)   - [ ] Docker (GPU)   - [ ] native Linux
- OS + GPU (e.g. Windows 11 + RTX 3060, or Ubuntu 24.04 no GPU):
- Commit (`git rev-parse --short HEAD`):

**Recording** (if it's about a clip)
<!-- Paste the output of `studio probe` (see docs/TESTING.md). Don't attach the video itself. -->
```json

```

**Render report** (if it's about a render)
<!-- Paste the contents of the `.report.json` next to the MP4, or the checklist from the Render tab. -->
```json

```

**Logs / errors**
<!-- The red error text in the app, the failed job line from `studio jobs`, or the last ~30 lines of
`docker compose logs worker` / `docker compose logs api`. -->
```

```

**Screenshots**
<!-- Drag images here. For caption/layout problems, a screenshot of the preview and of the rendered frame helps most. -->
