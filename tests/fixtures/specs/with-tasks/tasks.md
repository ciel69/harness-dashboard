# Implementation Plan: fixture-with-tasks

The fixture for the disk source: three closed tasks, one in progress, one open,
and two optional ones. `Mode:` is absent on purpose (the scanner must return
`null` rather than guess), and the nested bullet, the upper-case marker and the
plain bullet are lines that must not be counted.

## Tasks

- [x] 1. First closed task
  - Files: `serve.py`
- [x] 2. Second closed task
- [x] 3. Third closed task
- [~] 4. Task in progress
- [ ] 5. Open task
- [ ]* 6. Optional because of the asterisk after the checkbox
- [ ] 7. Optional because of the marker in its text (optional)
- [X] 8. An upper-case marker is not a task line
- 9. A plain bullet is not a task line either
