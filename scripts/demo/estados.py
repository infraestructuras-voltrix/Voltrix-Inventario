"""Datos aislados y comprobaciones para el lote de estado de Telemetría."""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from uuid import uuid4

from scripts.demo.entorno import BaseDeDatos, Entorno
from scripts.demo.equipos_falsos import Telemetria
from scripts.demo.salida import Respuesta, Salida

RUTA = "/activos/actualizaciones-estado"
INICIAL = "2026-11-29T14:00:00Z"
POSTERIOR = "2026-11-29T14:01:00Z"
ANTERIOR = "2026-11-29T13:59:00Z"
TIPOS_RESULTADO = (
    "actualizado", "sin_cambios", "anterior", "conflicto", "transicion_invalida", "desconocido",
)


@contextmanager
def activos_de_prueba(
    entorno: BaseDeDatos, estados: list[str], historia: str = "05"
) -> Iterator[tuple[str, list[str]]]:
    """Planta propia con un activo por estado (más un id que no existe), y la borra al final."""
    planta = f"HU{historia}-{uuid4().hex}"
    ids = [f"{planta}-PS-{i:02}" for i in range(1, len(estados) + 2)]
    filas = ",\n".join(
        f"('{id_}', '{planta}', 'panel_solar', '{estado}', 1, '{INICIAL}')"
        for id_, estado in zip(ids, estados)
    )
    entorno.sql(f"""
        BEGIN;
        INSERT INTO plantas (id, nombre, tipo, cliente_id, capacidad_instalada_kw, creado_en)
        VALUES ('{planta}', 'Demo HU-INV-{historia}', 'solar', 'DEMO-HU{historia}', 10, '{INICIAL}');
        INSERT INTO activos (id, planta_id, tipo, estado, capacidad_nominal_kw, actualizado_en)
        VALUES {filas};
        COMMIT;
    """)
    try:
        yield planta, ids
    finally:
        entorno.sql(f"""
            BEGIN;
            DELETE FROM activos WHERE planta_id = '{planta}';
            DELETE FROM plantas WHERE id = '{planta}';
            COMMIT;
        """)


def evidencia_bd(
    entorno: BaseDeDatos, salida: Salida, planta: str, momento: str,
) -> dict[str, tuple[str, str, str]]:
    consulta = (
        "SELECT id, estado, to_char(actualizado_en AT TIME ZONE 'UTC', "
        """'YYYY-MM-DD"T"HH24:MI:SS"Z"'), xmin::text FROM activos """
        f"WHERE planta_id = '{planta}' ORDER BY id"
    )
    filas = entorno.sql(consulta)
    salida.comando(entorno.texto_sql(consulta), "Consultar PostgreSQL")
    salida.evidencia(f"{momento} (id | estado | actualizadoEn | versión de fila)", [
        " | ".join(fila) for fila in filas
    ])
    return {id_: (estado, fecha, version) for id_, estado, fecha, version in filas}


def cambio(id_: str, estado: str, marca: str, **extra: Any) -> dict[str, Any]:
    return {"id": id_, "estado": estado, "actualizadoEn": marca, **extra}


def cuerpo(r: Respuesta) -> dict[str, Any]:
    return r.cuerpo if isinstance(r.cuerpo, dict) else {}


def resultados(r: Respuesta) -> list[dict[str, Any]]:
    items = cuerpo(r).get("resultados")
    return items if isinstance(items, list) and all(isinstance(x, dict) for x in items) else []


def lote_coincide(r: Respuesta, cambios: list[dict[str, Any]], esperados: list[str]) -> bool:
    conteos = Counter(esperados)
    datos = cuerpo(r)
    return (
        r.estado == 200
        and [x.get("id") for x in resultados(r)] == [x["id"] for x in cambios]
        and [x.get("resultado") for x in resultados(r)] == esperados
        and datos.get("resumen") == {tipo: conteos[tipo] for tipo in TIPOS_RESULTADO}
        and type(datos.get("duracionMs")) is int and datos["duracionMs"] >= 0
        and type(datos.get("workers")) is int and 1 <= datos["workers"] <= len(cambios)
    )


def estado_coincide(resultado: dict[str, Any], estado: str, marca: str) -> bool:
    try:
        return resultado.get("estadoVigente") == estado and datetime.fromisoformat(
            resultado["actualizadoEn"]
        ) == datetime.fromisoformat(marca)
    except (KeyError, TypeError, ValueError):
        return False


def escena_fallas(salida: Salida, telemetria: Telemetria, entorno: Entorno) -> None:
    escena = "Escena 5"
    salida.escena(5, "Telemetría reporta fallas",
                  "El equipo detecta fallas en dos lecturas y reenvía el mismo lote.")
    if not entorno.disponible:
        salida.omitir(escena, "lote sobre activos creados para la corrida", entorno.motivo)
        return

    try:
        with activos_de_prueba(entorno, ["operativo", "operativo"]) as (planta, ids):
            antes = evidencia_bd(entorno, salida, planta, "Antes de las lecturas")
            lecturas = [
                {"id": ids[0], "alarma": "sobretemperatura", "fechaHora": POSTERIOR},
                {"id": ids[1], "alarma": "falla eléctrica", "fechaHora": POSTERIOR},
            ]
            salida.evidencia("Lecturas con alarma", [str(lectura) for lectura in lecturas])
            cambios = [
                cambio(lectura["id"], "fuera_de_servicio", lectura["fechaHora"])
                for lectura in lecturas
            ]
            primera = telemetria.actualizar_estados(cambios)
            salida.respuesta(primera, 200, "Las fallas cambian el estado en Inventario.")
            despues = evidencia_bd(entorno, salida, planta, "Después del lote")
            salida.comprobar(escena, "Los dos activos pasan a fuera_de_servicio", (
                lote_coincide(primera, cambios, ["actualizado", "actualizado"])
                and all(antes[id_][0] == "operativo" and despues[id_][:2] == (
                    "fuera_de_servicio", POSTERIOR,
                ) for id_ in ids[:2])
            ))

            reenvio = telemetria.actualizar_estados(cambios)
            salida.respuesta(reenvio, 200, "Telemetría conserva la marca original al reintentar.")
            final = evidencia_bd(entorno, salida, planta, "Después del reintento")
            salida.comprobar(escena, "El reintento devuelve sin_cambios y conserva las filas", (
                lote_coincide(reenvio, cambios, ["sin_cambios", "sin_cambios"]) and final == despues
            ))
    except (KeyError, RuntimeError) as error:
        salida.comprobar(escena, f"Evidencia en PostgreSQL: {error}", False)
