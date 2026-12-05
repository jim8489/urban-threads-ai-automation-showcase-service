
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
