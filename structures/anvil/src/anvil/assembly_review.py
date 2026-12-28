"""Read-only assembly snapshot; exports must reverify the on-disk evidence."""

from copy import deepcopy
from .assembly_archives import read_assembly_run, export_assembly_csv, export_assembly_vtu


class AssemblyReview:
    def __init__(self, directory):
        loaded = read_assembly_run(directory)
        self.directory = loaded["directory"]
        self._case, self._result, self._report = loaded["case"], loaded["result"], loaded["report"]
        self.request_sha256 = self._result["request_sha256"]
        self.warnings = tuple(self._result["warnings"])

    @property
    def bodies(self):
        return deepcopy(self._result["bodies"])

    @property
    def bonds(self):
        return deepcopy(self._result["bonds"])

    @property
    def checks(self):
        return dict(self._result["checks"])

    @property
    def element_count(self):
        return len(self._case.mesh.tetrahedra)

    def spatial_data(self, scale=1.0):
        from .assembly_scene import spatial_data

        return spatial_data(self._case, self._result, scale)

    def export_csv(self, output):
        return export_assembly_csv(self.directory, output, expected_report=self._report)

    def export_vtu(self, output):
        return export_assembly_vtu(self.directory, output, expected_report=self._report)
