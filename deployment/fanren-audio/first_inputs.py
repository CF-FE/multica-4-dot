"""Prepare non-executable per-role inputs from the verified script and live register."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))

from first_episode import asset, canonical, compile_turns, digest, load, require
from first_release import baseline
import voice_catalog as catalog
import voice_sources


def prepare(spec, folder, read):
    require(spec["enabled"] is False, "preparation requires the disabled baseline")
    spec = dict(spec, **spec["roles_binding"])
    voice_sources.policy(spec, spec["issue_id"])
    asset(folder,spec["reference_index"])
    rows, speakers = compile_turns(spec,folder)
    catalog.mandate(spec,read)
    doc = catalog.readback(spec,read)
    catalog.check_turns(doc,speakers)
    entries = {}
    for name, turns in speakers.items():
        record = doc["entries"][name]
        slots = {"P"+p["turn"]:p for p,_ in turns}
        pilots = [n for n in doc["pilot_turns"] if n in slots]
        # Propose only. The lead confirms the exact slots before formal contract approval.
        order = pilots + [n for n in slots if n not in pilots]
        first = slots[order[0]]
        speaker = rows[first["turn"]]["speaker"]
        require(speaker == name and digest(rows[first["turn"]]["spoken_text"].encode()) == first["sha256"],
                "wrong first slot")
        fixed = name in spec["required_base"]
        entries[name] = dict(registry_id=record["registry_id"],revision=record["revision"],
                             material=record["material"],turns=record["turns"],pilots=pilots,
                             proposed_first=first["id"],first_text_sha256=first["sha256"],
                             proposed_representative=slots[order[1] if len(order)>1 else order[0]]["id"],
                             needs="fixed_reference_and_approval" if fixed else "builtin_and_frozen_first_text")
    return dict(schema="fanren.prepared-inputs/v1", scope=catalog.scope(spec), execution_permitted=False,
                register=spec["voice_register"], freeze_verified=False,
                inputs={k:spec[k]["sha256"] for k in ("source","tsv","spoken","mapping","reference_index")},
                entries=entries, required=["freeze_receipt","contracts","authorizations","independent_review",
                                           "worker_input_access","live_guard_and_window"])


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs",type=Path)
    args=parser.parse_args()
    spec=baseline()
    def read(*cmd):
        exe = os.environ["MULTICA_CLI_PATH"] if os.getenv("MULTICA_TASK_ID") else "multica"
        return load(subprocess.check_output([exe,"--workspace-id",spec["workspace_id"],
                                              *cmd,"--output","json"],timeout=25))
    print(canonical(prepare(spec,args.inputs.resolve(strict=True),read)).decode())
