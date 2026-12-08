#!/usr/bin/env python3
"""Prepare a compact, read-only wet-lab evidence snapshot for the static demo.

The inventory locates evidence; it does not contain measurements. Read only
the reviewed result tables, reports and figures listed below. Do not import
experiment plans, source code, personal paths, raw instrument metadata, or
the full artifact registry into the public-facing demo.
"""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re


DEC = "jshs_2027/wetlab_appendix_reproduction_v001/"
WET = "research_2026/wetlab/"
SEP = WET + "results_records_2026-09-26/"
APPENDIX = "wet_lab_results_report_and_raw_data_appendix.pdf"
SEM_REPORT = WET + "SEM_XRD_Day1_Day2_Assessment.pdf"
MATERIAL_REPORT = WET + "Integrated_SEM_XRD_FTIR_Assessment.md"
SEM_IMAGE = WET + "NBA58-26080269-CS-01/3/1_1584_2026_2169_3015.tif"
XRD_IMAGE = WET + "XRD_S1_S2_S3_ZIF8_reference.png"
SEM_ASSET = "assets/wetlab-sem.jpg"
XRD_ASSET = "assets/wetlab-xrd.jpg"
# These two narrative reports were read to curate the material-summary values
# below. If either changes, review the summary rather than silently retaining it.
REVIEWED_REPORTS = {
    SEM_REPORT: "38a834a734b07e8f8715806e7f90503dd86f7b252cc3a913080812d4156d8de9",
    MATERIAL_REPORT: "8df3418bfd07efc5ca62f3eee0062f9e63b703ee314271b169d7e6044aabf040",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class Inventory:
    def __init__(self, path, root=None):
        self.path = path.resolve()
        self.raw = self.path.read_bytes()
        self.rows = list(csv.DictReader(io.StringIO(self.raw.decode("utf-8-sig"))))
        self.by_locator = {r["artifact_locator"]: r for r in self.rows}
        if len(self.by_locator) != len(self.rows):
            raise ValueError("Duplicate artifact locators in inventory")
        self.root = root.resolve() if root else next(
            (p for p in self.path.parents if (p / (DEC + "RESULT.json")).is_file()),
            None,
        )
        if self.root is None:
            raise ValueError("Could not locate the research project; specify --root")
        self.sources = {}

    def read(self, locator, title, evidence_id=None, expected_hash=None):
        row = self.by_locator.get(locator)
        if row is None:
            raise ValueError(f"Missing required locator: {locator}")
        if not row["local_present_paths"]:
            raise ValueError(f"Evidence is not recorded as locally present: {locator}")
        if row["authority_locator_conflict"].lower() == "true":
            raise ValueError(f"Authority conflict in inventory: {locator}")
        path = (self.root / locator).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"Locator escapes project root: {locator}")
        raw = path.read_bytes()
        actual = sha256(raw)
        recorded_hash = row["recorded_local_sha256"]
        # The printed appendix has an inventory local locator but no historical
        # registry hash. Its hash is instead recorded in the reproduced RESULT.
        if not (recorded_hash or expected_hash) or actual != (recorded_hash or expected_hash):
            raise ValueError(f"Local SHA-256 does not match the recorded evidence: {locator}")
        if expected_hash and actual != expected_hash:
            raise ValueError(f"Local SHA-256 differs from related result: {locator}")
        if locator in REVIEWED_REPORTS and actual != REVIEWED_REPORTS[locator]:
            raise ValueError(f"Review the curated material summary for revised report: {locator}")
        ids = row["all_evidence_ids"].split("; ")
        if evidence_id is not None and evidence_id not in ids:
            raise ValueError(f"Unexpected evidence ID for {locator}")
        self.sources[locator] = {
            "id": evidence_id or row["primary_evidence_id"],
            "title": title,
            "locator": locator,
            "sha256": actual,
            "hashBasis": "inventory" if recorded_hash else "reproduction result",
        }
        return raw

    def json(self, locator, title):
        return json.loads(self.read(locator, title))

    def table(self, locator, title):
        return list(csv.DictReader(io.StringIO(self.read(locator, title).decode("utf-8-sig"))))


def jpeg_bytes(raw):
    # Only the optional refresh command needs Pillow, not the site/build.
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as source:
        image = source.convert("RGB")
        image.thumbnail((1200, 900))
        # Preserve the displayed pixels and scale bar, not source metadata.
        image.info.clear()
        out = io.BytesIO()
        image.save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue()


def ftir_points(raw):
    """Keep extrema per 10 cm^-1 bin, in source order, without normalization."""
    points = []
    for wn, trans in csv.reader(io.StringIO(raw.decode("utf-8-sig"))):
        x, y = float(wn), float(trans)
        # Some exports have a trailing 0%T point just outside the stated band.
        if 400 <= x <= 4000:
            points.append((x, y))
    if not points or any(b[0] <= a[0] for a, b in zip(points, points[1:])):
        raise ValueError("Unexpected FTIR wavenumber grid")
    if any(not 0 <= y <= 100.1 for _, y in points):
        raise ValueError("Unexpected FTIR transmittance values")
    bins = {}
    for i, (x, y) in enumerate(points):
        bins.setdefault(int((x - 400) // 10), []).append(i)
    keep = {0, len(points) - 1}
    for indexes in bins.values():
        keep.update((
            min(indexes, key=lambda i: points[i][1]),
            max(indexes, key=lambda i: points[i][1]),
        ))
    return [[round(points[i][0], 2), round(points[i][1], 2)] for i in sorted(keep)]


def build_snapshot(inv):
    report = inv.json(DEC + "RESULT.json", "Recomputed appendix summaries")
    ranking = inv.json(DEC + "RANKING_RESULT.json", "Paired contrasts and uncertainty")
    inv.read(DEC + "REPORT.md", "Reproduction and uncertainty report")
    inv.read(APPENDIX, "Printed wet-lab results appendix", expected_hash=report["source_document"]["sha256"])
    counts = report["counts"]
    if counts["substantive_discrepancies"] != 0:
        raise ValueError("Review unresolved discrepancies before updating the demo")
    n = ranking["design"]["n_experimental_units"]
    well_rows = inv.table(DEC + "data/A2_wells.csv", "Printed batch-level retention values")
    # A1 and A4 underlie the reproduced loading summaries; verify their provenance too.
    inv.read(DEC + "data/A1_matched_input.csv", "Matched-input RhB reference data")
    inv.read(DEC + "data/A4_loading.csv", "Apparent peptide loading reference data")
    forms = {"S3-P51": "p51", "S3-AHNP-GC": "ahnp", "S3-CGLTVSPWY": "cglt", "S3-unmodified": "control"}
    if set(ranking["mean_her2_retention_pct"]) != set(forms):
        raise ValueError("Unexpected formulation list")
    recognition = []
    for form in ranking["observed_ranking_on_her2"] + ["S3-unmodified"]:
        batch_rows = [r for r in well_rows if r["formulation"] == form and r["surface_condition"] == "HER2"]
        batch_rows.sort(key=lambda r: int(r["batch"]))
        if len(batch_rows) != n:
            raise ValueError(f"Incomplete batch means for {form}")
        values = report["paired_statistics"]["her2_vs_bsa"][form]
        rhb = report["rhb_matched_input_summary"][form]
        loading = report["peptide_loading_summary"].get(form)
        sensitivity = report["a280_intercept_sensitivity_summary"].get(form)
        recognition.append({
            "id": forms[form],
            "name": form.removeprefix("S3-") if form != "S3-unmodified" else "Peptide-free",
            "her2": ranking["mean_her2_retention_pct"][form],
            "bsa": values["mean_bsa_pct"],
            "batchHer2": [float(r["printed_batch_mean"]) for r in batch_rows],
            "rhbInput": rhb["mean_ug_per_mg"],
            "rhbInputSD": rhb["sd"],
            "loading": loading["mean_nmol_per_mg"] if loading else None,
            "loadingSD": loading["sd"] if loading else None,
            "loadingSingleIntercept": sensitivity["L_no_intercept_on_wash"] if sensitivity else None,
        })
    competition = report["paired_statistics"]["competition"]
    tests = [{
        "contrast": t["contrast"],
        "meanPP": t["mean_pp"],
        "ci95PP": t["ci95_pp"],
        "pHolm": t["p_holm_all_11_tests"],
    } for t in ranking["tests"]]

    # Release series are kept separate. Only the older source identifies its pH.
    inv.read(SEP + "pH_Release_Results_Record.md", "Release archive and limitations")
    original = inv.table(SEP + "data/release_pH5_original_summary.csv", "Original approximate pH 5 release")
    latest = inv.table(SEP + "data/release_latest_profiles.csv", "Later gray / low-release profiles")
    if any(float(r["pH"]) != 5.0 for r in original) or any(r["gray_pH"] or r["low_pH"] for r in latest):
        raise ValueError("Release condition labels changed; review the demo's labels")
    inv.read(SEP + "HER2_Recognition_Results_Record.md", "Separate September P51 pilot")
    pilot = inv.table(SEP + "data/HER2_recognition_condition_results.csv", "Pilot concentration summaries")
    pilot_labels = {
        "P51_HER2": "P51 · HER2",
        "peptide_free_HER2": "Peptide-free · HER2",
        "P51_no_HER2": "P51 · no HER2",
    }

    inv.read(SEM_REPORT, "SEM size and XRD assessment")
    inv.read(MATERIAL_REPORT, "Integrated SEM / XRD / FTIR interpretation")
    sem = jpeg_bytes(inv.read(SEM_IMAGE, "Representative S3 SEM field"))
    xrd = jpeg_bytes(inv.read(XRD_IMAGE, "Measured XRD patterns and calculated reference"))
    spectra = []
    for i, label in enumerate(("ZIF-8", "RhB@ZIF-8", "PDA@RhB@ZIF-8", "PDA control"), 1):
        raw = inv.read(WET + f"NBA58-26080269-CS-02/NBA58-26080269-CS-02-S{i}.CSV", f"FTIR S{i} instrument trace")
        spectra.append({"sample": f"S{i}", "label": label, "points": ftir_points(raw)})

    snapshot = {
        "schema": 1,
        "inventory": {
            "name": inv.path.name,
            "date": max(r["local_metadata_observed_utc"][:10] for r in inv.rows),
            "artifactCount": len(inv.rows),
            "sourceCount": len(inv.sources),
            "sha256": sha256(inv.raw),
        },
        "recognition": {
            "reproducedDate": report["generated_utc"][:10],
            "batches": n,
            "technicalWells": ranking["design"]["technical_wells_per_unit_per_condition"],
            "counts": counts,
            "forms": recognition,
            "competition": {
                "unblocked": competition["mean_unblocked_pct"],
                "blocked": competition["mean_blocked_pct"],
            },
            "tests": tests,
            "holmBelow05": len(ranking["significant_holm_over_11_tests"]),
        },
        "pilot": [
            {
                "label": pilot_labels[r["condition_id"]],
                "concentration": r["RhB_concentration_ug_per_mL"],
                "approximate": r["value_status"] == "approximate_as_reported",
            }
            for r in pilot
        ],
        "release": {
            "original": [[int(r["time_h"]), float(r["release_pct"])] for r in original],
            # Keep the low-release numbers as strings to preserve source precision.
            "latest": [[int(r["time_h"]), float(r["gray_square_release_pct"]) if r["gray_square_release_pct"] else None,
                        r["low_release_pct"]] for r in latest],
        },
        "materials": {
            "sem": {
                "image": SEM_ASSET,
                "coreUM": [1.31, 1.27],
                "noduleRangeNM": [64, 195],
                "noduleMedianNM": 84,
                "noduleCount": 17,
            },
            "xrd": {
                "image": XRD_ASSET,
                "s1s2Correlation": 0.999,
                "s3CorrelationRange": [0.986, 0.988],
                "s3PeakBackground": 8.8,
                "controlPeakBackground": [227, 314],
            },
            "ftir": {"spectra": spectra},
        },
        "sources": list(inv.sources.values()),
    }
    return snapshot, {SEM_ASSET: sem, XRD_ASSET: xrd}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--root", type=Path, help="Project root containing the indexed locators (normally auto-detected)")
    parser.add_argument("--html", type=Path, default=Path(__file__).resolve().parents[1] / "index.html")
    parser.add_argument("--check", action="store_true", help="Check that the embedded snapshot is up to date without editing")
    args = parser.parse_args()
    inv = Inventory(args.inventory, args.root)
    snapshot, assets = build_snapshot(inv)
    # Escape script delimiters even if a later source contains HTML-like text.
    payload = json.dumps(snapshot, ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    pattern = r'(<script type="application/json" id="wetlab-data">)\s*.*?(</script>)'
    old = args.html.read_text(encoding="utf-8")
    new, count = re.subn(pattern, lambda m: m[1] + "\n" + payload + "\n" + m[2], old, flags=re.S)
    if count != 1:
        raise ValueError("Expected one wetlab-data script in demo HTML")
    if args.check:
        if new != old:
            raise SystemExit("Embedded wet-lab snapshot is out of date")
        for locator, content in assets.items():
            path = args.html.parent / locator
            if not path.is_file() or path.read_bytes() != content:
                raise SystemExit(f"Wet-lab display asset is out of date: {locator}")
    else:
        for locator, content in assets.items():
            path = args.html.parent / locator
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        args.html.write_text(new, encoding="utf-8")
    print(f"{'Checked' if args.check else 'Prepared'} {len(inv.sources)} verified sources from {len(inv.rows)} artifact locators, including {len(assets)} display images.")


if __name__ == "__main__":
    main()
