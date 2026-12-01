"""Check the initially visible answer for the positive Pilot fixture. See README for the live oracle."""

import argparse
import re
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("answer", type=Path)
args = parser.parse_args()
text = " ".join(args.answer.read_text().casefold().split())
errors = []
for label in ("LI Lab - Pilot Macs", "LI Lab - Pilot Notice"):
    if label.casefold() not in text:
        errors.append(f"Missing fixture name: {label}")
if not re.search(r"\b(scope|scoped|targets?|targeted|eligible|applies)\b", text):
    errors.append("Missing explanation of the policy scope")
if re.search(r"\b(hardware model|model identifier|os version|operating system version|data type|input type|pop[- ]?up choices)\b", text):
    errors.append("Unrelated inventory or field metadata is visible")
if errors:
    raise SystemExit("\n".join(errors))
print("Pilot answer passes the visible-text checks. Compare its meaning with the Jamf observations in R1.")
