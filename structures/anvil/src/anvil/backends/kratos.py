"""Native Kratos backend; no eager Kratos import in the ANVIL host."""
from dataclasses import dataclass
from pathlib import Path


@dataclass
class KratosBackend:
    python: str | Path | None = None
    timeout_s: float = 120
    diagnostics_root: str | Path = "runs"

    def solve(self, case):
        from ..kratos_native import run_kratos
        _,result,_ = run_kratos(case,self.diagnostics_root,python=self.python,timeout_s=self.timeout_s)
        return result
