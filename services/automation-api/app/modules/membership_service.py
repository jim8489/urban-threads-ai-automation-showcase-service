
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_models import OrganizationMembership
from app.modules.models import Organization


READ_ROLES = frozenset(
    {
        "owner",
        "admin",
        "manager",
        "agent",
        "analyst",
    }
)

WRITE_ROLES = frozenset(
    {
        "owner",
        "admin",
        "manager",
        "agent",
    }
)

ADMIN_ROLES = frozenset(
    {
        "owner",
        "admin",
    }
)

ASSIGNABLE_ROLES = frozenset(
    {
        "admin",
        "manager",
        "agent",
        "analyst",
    }
)

ADMIN_MANAGED_ROLES = frozenset(
    {
        "manager",
        "agent",
        "analyst",
    }
)


def can_read(role: str) -> bool:
    """Return whether a role can read organization resources."""

    return role in READ_ROLES


def can_write(role: str) -> bool:
    """Return whether a role can create or update ordinary resources."""

    return role in WRITE_ROLES


def can_administer(role: str) -> bool:
    """Return whether a role has organization administration privileges."""

    return role in ADMIN_ROLES


def can_invite_role(actor_role: str, invited_role: str) -> bool:
    """Check whether an actor may invite someone with the given role."""

    if invited_role not in ASSIGNABLE_ROLES:
        return False

    if actor_role == "owner":
        return True

    if actor_role == "admin":
        return invited_role in ADMIN_MANAGED_ROLES

    return False


def can_manage_member(
    actor_role: str,
    target_role: str,
) -> bool:
    """Check whether an actor may manage a member with the target role."""

    if actor_role == "owner":
        return target_role in READ_ROLES

    if actor_role == "admin":
        return target_role in ADMIN_MANAGED_ROLES

    return False


async def get_active_membership(
    session: AsyncSession,
    user_id: UUID,
    organization_id: UUID,
) -> OrganizationMembership | None:
    """Find an active membership for a user in a particular organization."""

    statement = select(OrganizationMembership).where(
        OrganizationMembership.user_id == user_id,
        OrganizationMembership.organization_id == organization_id,
        OrganizationMembership.status == "active",
    )

    return await session.scalar(statement)


async def list_active_memberships(
    session: AsyncSession,
    user_id: UUID,
) -> list[tuple[OrganizationMembership, Organization]]:
    """List all active organization memberships for a user."""

    statement = (
        select(OrganizationMembership, Organization)
        .join(
            Organization,
            Organization.id == OrganizationMembership.organization_id,
        )
        .where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == "active",
        )
        .order_by(Organization.name)
    )

    result = await session.execute(statement)

    return list(result.all())
