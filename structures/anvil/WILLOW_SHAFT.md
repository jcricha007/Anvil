# WILLOW shaft displacement screen

In WILLOW, export Motor_shaft using File > ANVIL and WHISPER component.
Use a fresh directory. In the ANVIL environment with CalculiX 2.23 configured,
run the following illustrative case on a transfer with a 1 mm initial size.

```powershell
python -m anvil.willow_shaft .\shaft --force-n 1 0 5 --young-pa 2e11 --poisson 0.30 --ratio 1.15
```

Replace the force and material with independently justified inputs. Force
components use the WILLOW local axes, with positive Z toward the intake.
The rear face is clamped in translation. The front plane carries a distributed
force. Bearing supports, shaft torque, rotation, fatigue and stress convergence
are outside this static check. Net fan thrust alone does not determine shaft load.

ANVIL verifies the transfer hashes and units and remeshes the STEP at three
sizes. The report retains the numerical checks, printed-displacement
rounding diagnostics, mesh counts and the force-weighted end displacement.
Both successive relative changes must meet the tolerance (default 2%).
Each native solution must independently pass ANVIL checks. A nonzero exit
means the study failed or convergence was not demonstrated. Review run.json
in the new study directory and the child solution reports.
