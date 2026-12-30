"""Start HealthGuard AI:  python run.py   (add --demo to explore with invented data)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    from healthguard.app import main
    sys.exit(main())
