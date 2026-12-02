from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from autobot.knowledge import Knowledge
@pytest.fixture(scope='session')
def knowledge():return Knowledge()
