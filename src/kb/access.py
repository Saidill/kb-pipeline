"""Role to access-label mapping. Every search and trace path uses this, nothing else."""

from kb.config import ROLE_ACCESS
from kb.models import Role


def allowed_access(role: Role | str) -> list[str]:
    """Access labels the role may see, sorted. Unknown roles raise ValueError (no default)."""
    validated = Role(role)  # raises ValueError for unknown roles
    return sorted(ROLE_ACCESS[validated.value])
