"""The telemetry plane's runtime half: the collection pass and its watermark.

`docs/telemetry-plane.md` / `.opencode/specs/telemetry-plane/design.md`: the
`telemetry` layer is where the board's data is *produced* - the collection pass
(`ingest.py`), the later joins, triggers and the judge. The layer sits between
`sources` (which reads a store) and `app` (which serves it), and its allowed
edges are narrow on purpose: `util`, `domain`, `sources.base`, `telemetry`
(`tests/test_layering.py`). Importing the writer is therefore done one layer up,
in the entry point, not here.

`harness/telemetry/` is the runtime-agnostic core (`test_adapter_contract.py`):
no module here names a concrete runtime, and a runtime is data from the registry.
"""
