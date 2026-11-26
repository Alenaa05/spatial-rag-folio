"""Legacy metadata refresh is replaced by source-based report preparation."""
from run_pipeline import cmd_build
import sys
if __name__ == "__main__":
    cmd_build(sys.argv[1] if len(sys.argv) > 1 else None)
