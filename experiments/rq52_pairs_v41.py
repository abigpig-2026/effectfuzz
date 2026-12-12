import sys
sys.path.insert(0, "/wfx"); sys.path.insert(0, "/wfx/experiments"); sys.path.insert(0, "/wfx/legacy_2.4.1")
import rq52_pairs
from ef4_v41_gate import V41Gate
rq52_pairs.Gate = V41Gate
sys.argv = ["rq52_pairs.py"]
rq52_pairs.main()
