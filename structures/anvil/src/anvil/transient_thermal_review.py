"""Read-only transient snapshots and reuse of the physical thermal spatial view."""

from copy import deepcopy
from .models import CaseError
from .thermal_solid_review import ThermalSolidReview
from .transient_thermal_archives import (
    read_transient_run,
    export_transient_csv,
    export_transient_vtu,
)


class TransientThermalReview:
    def __init__(self, directory):
        loaded = read_transient_run(directory)
        self.directory = loaded["directory"]
        self._case, self._result, self._report = (
            loaded["case"],
            loaded["result"],
            loaded["report"],
        )
        self.request_sha256 = self._result["request_sha256"]

    @property
    def steps(self):
        return deepcopy(self._result["steps"])

    @property
    def warnings(self):
        return tuple(self._result["warnings"])

    def step(self, index):
        if type(index) is not int or not 1 <= index <= len(self._result["steps"]):
            raise CaseError("Select a completed thermal step (one-based).")
        return TransientStepReview(self, index)

    def export_csv(self, output):
        return export_transient_csv(
            self.directory, output, expected_report=self._report
        )

    def export_vtu(self, output, step):
        return export_transient_vtu(
            self.directory, output, step, expected_report=self._report
        )


class TransientStepReview(ThermalSolidReview):
    def __init__(self, parent, index):
        self.parent, self.index = parent, index
        self.directory, self.request_sha256 = parent.directory, parent.request_sha256
        self._case, self._report = parent._case, parent._report
        self._result = parent._result["steps"][index - 1]
        self.warnings = parent.warnings
        self.time_s = self._result["time_s"]

    def export_csv(self, output):
        return self.parent.export_csv(output)

    def export_vtu(self, output):
        return self.parent.export_vtu(output, self.index)
