import json
import time
import unittest
from pathlib import Path

out=Path('results/m1r');start=time.perf_counter()
suite=unittest.defaultTestLoader.discover('tests')
with (out/'tests-final.txt').open('w') as stream:
    result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
report={'executed':result.testsRun,'passed':result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped),
        'failed':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'runtime_seconds':time.perf_counter()-start}
(out/'test-results.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
raise SystemExit(not result.wasSuccessful())
