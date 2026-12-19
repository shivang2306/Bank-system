from __future__ import annotations

from fastapi import APIRouter, Depends

from ..auth import Identity, require_admin
from ..schemas import SimulationRequest, SimulationReset, SimulationResult
from ..services.simulation import reset_simulation, run_simulation

router = APIRouter(prefix="/simulation", tags=["simulation"])


@router.post("/run", response_model=SimulationResult)
def run(body: SimulationRequest, _: Identity = Depends(require_admin)):
    """Run N threads at once. mode 'broken' is INTENTIONALLY BUGGY (demo only)."""
    return run_simulation(body)


@router.post("/reset", response_model=SimulationReset)
def reset(_: Identity = Depends(require_admin)):
    """Restore seed balances; delete transactions with id 1000..999,999,999."""
    return reset_simulation()
