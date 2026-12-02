from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from autobot.ocr import native_self_check
print(native_self_check())
