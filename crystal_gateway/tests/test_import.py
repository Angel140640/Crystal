def test_package_imports():
    from crystal_gateway import CrystalGatewayClient, GatewayState
    assert CrystalGatewayClient is not None
    assert GatewayState.DISCONNECTED.value == "disconnected"
