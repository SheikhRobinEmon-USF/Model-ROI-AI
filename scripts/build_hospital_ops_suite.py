"""Build, or check, the frozen Hospital Ops suite from its committed source snapshot.

    python scripts/build_hospital_ops_suite.py          # rewrite cases.jsonl and manifest.json
    python scripts/build_hospital_ops_suite.py --check  # fail if the committed files differ from a rebuild

Needs only ModelROI. After an intentional rebuild, put the printed SHA-256 in
FROZEN_DATASET_SHA256 in src/modelroi/datasets/hospital_ops.py and raise DATASET_VERSION.
"""

import argparse
import json
import sys

from modelroi.datasets import hospital_ops


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    folder = hospital_ops.FOLDER
    if args.check:
        data, manifest = hospital_ops.build(json.loads((folder / "source_snapshot.json").read_text()))
        expected = json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        if (folder / "cases.jsonl").read_bytes() != data or (folder / "manifest.json").read_text() != expected:
            sys.exit("The committed suite differs from a rebuild of its snapshot.")
        hospital_ops.load_suite()
        print(f"Suite matches its snapshot and the frozen hash {manifest['dataset_sha256']}.")
        return
    manifest = hospital_ops.write(folder)
    print(f"Wrote {manifest['case_count']} cases. Dataset SHA-256: {manifest['dataset_sha256']}")


if __name__ == "__main__":
    main()
