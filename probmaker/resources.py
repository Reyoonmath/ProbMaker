"""Local work folders and optional curriculum data."""

import os
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
MATHDB = Path(os.environ.get("PROBMAKER_MATHDB", PROJECT / ".work" / "bank")).resolve()


def exchange_root():
    return Path(os.environ.get("PROBMAKER_EXCHANGE", PROJECT / ".work" / "exchange")).resolve()


def enable_mathdb():
    if not (MATHDB / "mathconceptdb").is_dir():
        raise ValueError("단원표를 PROBMAKER_OUTLINE에 지정하고 기출 원장에는 registration.curriculum을 기록하세요.")
    if str(MATHDB) not in sys.path:
        sys.path.insert(0, str(MATHDB))
