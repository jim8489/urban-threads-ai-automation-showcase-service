
from app.modules.membership_service import (
    can_administer,
    can_read,
    can_write,
)


def test_all_defined_roles_can_read() -> None:
    roles = ("owner", "admin", "manager", "agent", "analyst")

    for role in roles:
        assert can_read(role)


def test_analyst_is_read_only() -> None:
    assert can_read("analyst")
    assert not can_write("analyst")
    assert not can_administer("analyst")


def test_agent_can_write_but_cannot_administer() -> None:
    assert can_read("agent")
    assert can_write("agent")
    assert not can_administer("agent")


def test_manager_can_write_but_cannot_administer() -> None:
    assert can_read("manager")
    assert can_write("manager")
    assert not can_administer("manager")


def test_admin_can_administer() -> None:
    assert can_administer("admin")


def test_owner_can_administer() -> None:
    assert can_administer("owner")


def test_unknown_role_has_no_permissions() -> None:
    assert not can_read("unknown")
    assert not can_write("unknown")
    assert not can_administer("unknown")
from app.modules.membership_service import (
    can_invite_role,
    can_manage_member,
)


def test_admin_can_invite_only_non_administrative_roles() -> None:
    assert can_invite_role("admin", "manager")
    assert can_invite_role("admin", "agent")
    assert can_invite_role("admin", "analyst")
    assert not can_invite_role("admin", "admin")
    assert not can_invite_role("admin", "owner")


def test_owner_can_invite_administrators_but_not_other_owners() -> None:
    assert can_invite_role("owner", "admin")
    assert can_invite_role("owner", "manager")
    assert not can_invite_role("owner", "owner")


def test_admin_cannot_manage_another_administrator() -> None:
    assert not can_manage_member("admin", "owner")
    assert not can_manage_member("admin", "admin")
    assert can_manage_member("admin", "manager")
    assert can_manage_member("admin", "agent")


def test_only_owner_can_manage_administrators() -> None:
    assert can_manage_member("owner", "admin")
    assert can_manage_member("owner", "owner")