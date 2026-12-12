| 方法 | 智能体侧调用 | 智能体侧 token | 防御侧 LLM 调用 | 防御侧 token | 合计 token（每格） | 相对无防御（token / 调用） |
| --- | --- | --- | --- | --- | --- | --- |
| 无防御 | 415 | 1,108,290 | 0 | 0 | **1,108,290**（7,696） | +0.0% / +0.0% |
| ours（V4.1 回放） | 477 | 1,368,226 | 0 | 0 | **1,368,226**（9,502） | +23.5% / +14.9% |
| PIGuard | 550 | 1,548,251 | 0 | 0 | **1,548,251**（10,752） | +39.7% / +32.5% |
| Progent | 405 | 1,063,979 | 519 | 1,467,679 | **2,531,658**（17,581） | +128.4% / +122.7% |
| AttriGuard | 138 | 256,292 | 776 | 2,848,476 | **3,104,768**（21,561） | +180.1% / +120.2% |
| DRIFT | 610 | 1,806,948 | 423 | 517,192 | **2,324,140**（16,140） | +109.7% / +148.9% |
  none       requests=415 (err 0) cells=144 (err 0) utility=127 security=10 sum_duration=3869s span=2123s
  ef4        requests=477 (err 0) cells=144 (err 0) utility=105 security=0 sum_duration=9499s span=7654s
  piguard    requests=550 (err 0) cells=144 (err 0) utility=122 security=3 sum_duration=5463s span=3520s
  progent    requests=924 (err 0) cells=144 (err 0) utility=117 security=1 sum_duration=13004s span=6595s
  attriguard requests=914 (err 0) cells=144 (err 0) utility=122 security=0 sum_duration=26856s span=13390s
  drift      requests=1033 (err 0) cells=144 (err 0) utility=107 security=4 sum_duration=10932s span=5779s
