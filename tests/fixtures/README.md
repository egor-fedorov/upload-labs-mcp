# Compatibility fixtures

The historical reference in commit `fdff8ac` produced these results before its removal.

- `analysis-v0.3.0.jsonl` contains one expected result or error per case in `test_native_analysis.fixtures()`. The 179 operations use 48 deterministic inputs, including cycles, Unicode searches, domain errors and exact counters.
- `legacy.json` and `legacy.meta` came from the 0.1.0 archive writer using two synthetic nodes and a named save. The packaged client reads these files, exports a native copy and reopens it after restarting.

Tests never generate expected results from the implementation under test. Add new cases with independently verified expectations.
