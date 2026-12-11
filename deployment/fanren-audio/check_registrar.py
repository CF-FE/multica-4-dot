"""Run the isolated registration tests with the deployed Mac code and temporary ledgers."""
import json
from pathlib import Path
import sys
import unittest

here = Path(__file__).resolve().parent
root = Path("/Users/ghy/.config/decision-service/fanren-cover")
settings = json.loads((here / "settings.json").read_bytes())
sys.path[:0] = [str(here / "release/registrar/tests"), str(root / settings["scripts"]),
                str(root / settings["runtime"])]
suite = unittest.defaultTestLoader.loadTestsFromNames(["test_managed_reads", "test_audio_managed_tickets"])
sys.exit(not unittest.TextTestRunner().run(suite).wasSuccessful())
