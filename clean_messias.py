"""Small, GPU-free repairs to input/messias_en_egestorff.txt.

fetch_egestorff.py writes that file (Google's and Tesseract's OCR of Egestorff,
voted and language-model corrected). Both readings share a few word-spacing
slips, which the vote cannot see: "donot" for "do not" (67 times), "eachother"
for "each other" (52).

Only an explicit list, each entry checked against the text, because a general
"split an unknown word into two known ones" rule was tried and is wrong here:
the word list lacks real 1826 words (purport, odorous, therewith, whereon,
inmost), and every one of them was split.

Idempotent. Prints what it changed.

    python clean_messias.py            # apply
    python clean_messias.py --dry-run  # count only
"""
import re
import sys
from pathlib import Path

TEXT = Path(__file__).parent / "input" / "messias_en_egestorff.txt"
# run-together form (any case of the first letter) -> the two words
FIXES = {"donot": "do not", "eachother": "each other", "Eachother": "Each other", "Donot": "Do not"}


def main() -> int:
    dry = "--dry-run" in sys.argv
    text = TEXT.read_text(encoding="utf-8")
    total = 0
    for bad, good in FIXES.items():
        text, n = re.subn(rf"\b{bad}\b", good, text)
        total += n
        print(f"{bad!r} -> {good!r}: {n}", file=sys.stderr)
    if not dry:
        TEXT.write_text(text, encoding="utf-8")
    print(f"{total} replacement(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
