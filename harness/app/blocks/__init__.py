"""`app/blocks/` - the dashboard as independent blocks instead of one snapshot.

Each module is one piece of the engine, and none of them knows the HTTP layer:

* `revision.py`  - what a block's content hashes to (53 bits over masked data);
* `store.py`     - the last value per block: serialized bytes, a budget, eviction;
* `scheduler.py` - fingerprints, clock buckets, the two pools, the frame decision;
* `hub.py`       - connections, their subscriptions, "last value per block",
                   and the `job` fan-out every live connection receives.

Read-only by construction: nothing here opens a file or writes one.
"""
