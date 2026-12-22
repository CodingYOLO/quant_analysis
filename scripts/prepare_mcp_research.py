"""Prepare only a private local candidate. No deployment or flag edits."""
import os

if __package__:
    from . import prepare_mcp_batch2 as prior
else:
    # The documented isolated launcher (-I) does not include this directory.
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import prepare_mcp_batch2 as prior

BASE = {**prior.BASE, **prior.TARGET}
CEILING = prior.CEILING + ('close_concept', 'close_flow', 'close_industry', 'daily_bars', 'daily_indicators', 'last_breadth', 'screen_candidates', 'screen_changes', 'weakest')
TARGET = {
    "mcp_server/batch_policy.py": "6e0ccf18ef39ccad77d9ca281f485a6e960857297cd4b9c1ef8ff02002af2c83",
    "mcp_server/research_preview.py": "e9878751ba7aebeb379331cceead23a461f8b2747ba9444f9861380d4fa1a3af",
    "mcp_server/closed_research.py": "04d02a7b65ec187b1a1445053957c8d3eedba7010efd69cca2eb7c599af53da0",
    "app/strategy/mcp_p1_local.py": "7a2b0ae06923099c4989fec48b2140d98204f575e3bd71ab20b00337f7ad8c2e",
    "mcp_server/daily_research.py": "484302fcfa88a72c934d165e34a38190cf79368262e76a2476c7c570e3748e4e",
    "app/web/mcp_readonly.py": "9951d41fd555a98e4e9dd82b22b3f9be627e3bacb67e0ecc06f28bbf70f08c8c"
}


def stage():
    return prior.stage(baseline=BASE, target=TARGET, ceiling=CEILING, prefix="astock-research-")


if __name__ == "__main__":
    os.umask(0o077)
    print(stage())
