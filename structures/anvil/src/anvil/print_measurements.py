"""Read support-free mass observations without modifying CAD or material data."""
from hashlib import sha256
import json
import math
from pathlib import Path
import statistics


def _record(row, specimen, grams, scale):
    if not all(isinstance(v, str) and v.strip() and len(v) <= 120 for v in (specimen, scale)):
        raise ValueError("Enter a specimen ID and scale or test record reference.")
    if type(grams) not in (int, float) or not math.isfinite(grams) or grams <= 0:
        raise ValueError("Measured grams must be positive and finite.")
    return dict(format="helix-mass-1", step_sha256=row["sha256"], specimen=specimen.strip(),
                scale=scale.strip(), grams=grams)


def _key(record):
    identity = record["specimen"].casefold().encode()
    return "mass-"+record["step_sha256"]+"-"+sha256(identity).hexdigest()+".json"


def observations(folder, row):
    folder = Path(folder)
    samples = []
    for path in sorted(folder.glob("mass-"+row["sha256"]+"-*.json")):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192 or len(samples) >= 1000:
            raise ValueError("Invalid or oversized mass record set.")
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise ValueError("Expected one scale reading per record.")
        item = _record(row, doc.get("specimen"), doc.get("grams"), doc.get("scale"))
        if item != doc or _key(item) != path.name:
            raise ValueError("Mass observation does not match its specimen or print assignment.")
        samples.append(item)
    if not samples:
        return None
    weights = [s["grams"] for s in samples]
    mean = statistics.mean(weights)
    return dict(samples=samples, count=len(samples), mean_g=mean,
                stddev_g=statistics.stdev(weights) if len(weights) > 1 else None,
                cad_minus_mean_g=row["mass_kg"]*1000-mean,
                error_pct=100*(row["mass_kg"]*1000/mean-1))
