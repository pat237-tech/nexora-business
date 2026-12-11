from .conftest import establishments_of, register_owner


def test_register_and_read():
    a = register_owner()
    assert len(establishments_of(a)) == 1
