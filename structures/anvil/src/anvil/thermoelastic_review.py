"""Read-only coupled snapshot, with exports bound to both native archives."""

import numpy as np
from .assembly_review import AssemblyReview
from .thermoelastic_archives import read_thermoelastic_run, export_thermoelastic_csv, export_thermoelastic_vtu


class ThermoelasticReview(AssemblyReview):
    has_temperature_field = True

    def __init__(self, directory):
        loaded = read_thermoelastic_run(directory)
        self.directory = loaded["directory"]
        self._case, self._result, self._report = loaded["case"], loaded["result"], loaded["report"]
        self.request_sha256 = self._result["request_sha256"]
        self.warnings = tuple(self._result["warnings"])
        self.reference_temperature_k = self._case.reference_temperature_k

    def spatial_data(self, scale=1.):
        data = super().spatial_data(scale)
        for key in ("temperature_k", "ip_temperature_k", "ip_total_strain_engineering", "ip_thermal_strain_engineering", "ip_elastic_strain_engineering"):
            data[key] = np.array(self._result[key])
        return data

    def export_csv(self, output):
        return export_thermoelastic_csv(self.directory, output, expected_report=self._report)

    def export_vtu(self, output):
        return export_thermoelastic_vtu(self.directory, output, expected_report=self._report)
