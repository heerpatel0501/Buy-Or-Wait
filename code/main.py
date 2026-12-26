import os
import sys

# Allow `python code/main.py` from repo root without shadowing stdlib `code`
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from main import main

if __name__ == "__main__":
    main()
