"""Tesseract is selected explicitly; default configuration produces no OCR claims."""
import csv
import io
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass
class Extraction:
    fields: dict
    confidence: dict
    raw_text: str = ""


class OCRProvider(Protocol):
    name: str

    def extract(self, data: bytes, mime: str) -> Extraction: ...


class DisabledProvider:
    name = "disabled"

    def extract(self, data: bytes, mime: str) -> Extraction:
        raise RuntimeError("OCR provider is not configured")


def parse_labeled_text(raw: str, confidence: float) -> Extraction:
    # Conservative labeled extraction. Ambiguous/unlabeled text remains for manual review.
    labels = {
        "patient name": "patient_name", "blood group": "required_blood_group",
        "component": "component_type", "donation type": "component_type",
        "units required": "units_required", "hospital name": "hospital_name",
        "hospital address": "hospital_address", "required by": "required_by",
        "attendant name": "attendant_name", "attendant phone": "attendant_phone",
    }
    fields = {}
    for line in raw.splitlines():
        match = re.match(r"^\s*([A-Za-z ]+)\s*:\s*(.+?)\s*$", line)
        if not match:
            continue
        key = labels.get(match[1].strip().lower())
        if key is None:
            continue
        value = match[2].strip()
        if key == "required_blood_group":
            value = value.upper().replace(" ", "")
        if key == "component_type":
            value = value.upper().replace(" ", "_")
        fields[key] = value
    return Extraction(fields, dict.fromkeys(fields, confidence), raw[:100_000])


class TesseractProvider:
    name = "tesseract-5"

    def extract(self, data: bytes, mime: str) -> Extraction:
        version = subprocess.run(["tesseract", "--version"], check=True, timeout=5,
                                 capture_output=True, text=True)
        if not version.stdout.startswith("tesseract 5."):
            raise RuntimeError("Tesseract 5 is required")
        with tempfile.TemporaryDirectory(prefix="yrc-ocr-") as folder:
            root = Path(folder)
            document = root / "input"
            document.write_bytes(data)
            document.chmod(0o600)
            if mime == "application/pdf":
                subprocess.run(
                    ["pdftoppm", "-png", "-scale-to", "2500", "-f", "1", "-l", "10",
                     str(document), str(root / "page")], check=True, timeout=45,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                pages = sorted(root.glob("page-*.png"))
            else:
                pages = [document]
            lines, scores = [], []
            for page in pages:
                result = subprocess.run(
                    ["tesseract", str(page), "stdout", "-l", "eng", "tsv"],
                    check=True, timeout=30, capture_output=True, text=True,
                )
                previous_line, words = None, []
                for row in csv.DictReader(io.StringIO(result.stdout), delimiter="\t"):
                    if not row.get("text", "").strip():
                        continue
                    line = (row["page_num"], row["block_num"], row["par_num"], row["line_num"])
                    if previous_line is not None and line != previous_line:
                        lines.append(" ".join(words))
                        words = []
                    previous_line = line
                    words.append(row["text"])
                    score = float(row["conf"])
                    if score >= 0:
                        scores.append(score / 100)
                lines.append(" ".join(words))
            return parse_labeled_text("\n".join(lines), min(scores, default=0))
