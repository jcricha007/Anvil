"""Extra sealed-history checks at ANVIL's pressure import and replay boundary."""
from math import isfinite
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import sleep

from whisper import pressure_exchange as exchange
from whisper.pressure_exchange import read_surface


def series(raw, name, required, checkpoint=lambda: None):
    """Parse every saved sample. Incomplete live output cannot release a structural load."""
    header = None
    previous = None
    count = 0
    for number, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1):
        if number % 1024 == 0:
            checkpoint()
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            cols = re.sub(r"\(([^()]*\s[^()]*)\)", r" \1 ", line.lstrip("#")).split()
            if cols and cols[0] == "Time":
                if header is not None or not required.issubset(cols) or len(set(cols)) != len(cols):
                    raise ValueError(f"{name} has a repeated or invalid time header.")
                header = cols
            continue
        values = line.replace("(", " ").replace(")", " ").split()
        if header is None or len(values) != len(header) or line.count("(") != line.count(")"):
            raise ValueError(f"{name} has an incomplete record at line {number}.")
        try:
            row = [float(v) for v in values]
        except ValueError as exc:
            raise ValueError(f"{name} has a nonnumeric sample at line {number}.") from exc
        if not all(map(isfinite, row)) or row[0] < 0 or previous is not None and row[0] <= previous:
            raise ValueError(f"{name} requires finite samples with strictly increasing times.")
        count += 1
        previous = row[0]
    if not count:
        raise ValueError(f"{name} has no samples.")
    return count, previous


def verify(folder, packet, checkpoint=lambda: None):
    if packet.get("source_kind") != "slipstream":
        return packet
    from whisper.slipstream.pressure import inventory
    root = Path(folder)
    names = inventory(root)
    ends = []
    for key, filename, required in (("forceCoeffs1", "coefficient.dat", {"Cd", "Cl"}),
                                    ("forces1", "force.dat", {"pressure_x", "viscous_x"})):
        candidates = [n for n in names if n.startswith(f"case/postProcessing/{key}/")
                      and n.endswith("/"+filename)]
        if len(candidates) != 1 or len(candidates[0].split("/")) != 5:
            raise ValueError(f"Require one sealed {key} history. Review restart segments separately.")
        path = root/candidates[0]
        if list(path.parent.parent.glob("*/"+filename)) != [path]:
            raise ValueError(f"Ambiguous {key} history on disk.")
        raw = exchange._read(path, 64*1024**2)
        _, end = series(raw, filename, required, checkpoint)
        ends.append(end)
    if not ends[0] == ends[1] == packet["sample_time"]:
        raise ValueError("The final coefficient, force and wall sample times must agree.")
    return packet


def inspect_pressure(directory, *args, **kwargs):
    packet = exchange.inspect_pressure(directory, *args, **kwargs)
    return verify(Path(directory)/"source", packet, kwargs.get("checkpoint", lambda: None))


def pressure_from_run(directory, *args, **kwargs):
    packet = exchange.pressure_from_run(directory, *args, **kwargs)
    return verify(directory, packet, kwargs.get("checkpoint", lambda: None))


def _publish(operation, target, checkpoint):
    """Allow short Windows directory sharing conflicts without replacing an existing bundle."""
    for delay in (0., .05, .15, .4):
        if delay:
            sleep(delay)
            checkpoint()
        try:
            return operation()
        except PermissionError as exc:
            if (getattr(exc, "winerror", None) not in (5, 32, 33) or delay == .4
                    or target.exists() or target.is_symlink()):
                raise


def export_pressure(run, output, **kwargs):
    run, output = Path(run).absolute(), Path(output).absolute()
    if not (run/"whisper-evidence.json").is_file():
        return exchange.export_pressure(run, output, **kwargs)
    exchange._no_link_path(run)
    exchange._no_link_path(output.parent)
    if output.exists() or output.is_relative_to(run):
        raise ValueError("Choose a new output folder outside the run.")
    checkpoint = kwargs.get("checkpoint", lambda: None)
    with TemporaryDirectory(dir=output.parent, prefix=".av-") as tmp:
        bundle = Path(tmp)/"p"
        packet = _publish(lambda: exchange.export_pressure(run, bundle, **kwargs), bundle, checkpoint)
        verify(bundle/"source", packet, checkpoint)
        checkpoint()
        _publish(lambda: bundle.rename(output), output, checkpoint)
        return packet
