import pytest

from simulador import servicio


@pytest.fixture(autouse=True)
def hoy_fijo(monkeypatch):
    """Los datos de prueba son de noviembre de 2026: se fija 'hoy' para que los tests no dependan del reloj."""
    estado = {"hoy": "2026-11-04"}
    monkeypatch.setattr(servicio, "hoy_local", lambda zona="America/Montevideo": estado["hoy"])
    monkeypatch.setattr(servicio.time, "sleep", lambda s: None)
    return estado
