"""Comprobaciones HTTP, de admisión y de trazabilidad de la HU-INV-07."""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any
from uuid import UUID

from scripts.demo.equipos_falsos import ClienteApi
from scripts.demo.salida import Respuesta, Salida


def identificador_valido(id_: str) -> bool:
    try:
        return str(UUID(id_)) == id_.lower()
    except ValueError:
        return False


def error_valido(r: Respuesta, estado: int, codigo: str) -> bool:
    datos = r.cuerpo if isinstance(r.cuerpo, dict) else {}
    cabecera = r.cabeceras.get("x-request-id", "")
    detalles = datos.get("detalles", [])
    return (
        r.estado == estado
        and r.cabeceras.get("content-type", "").split(";")[0] == "application/json"
        and datos.get("codigo") == codigo
        and isinstance(datos.get("mensaje"), str) and bool(datos["mensaje"].strip())
        and datos.get("requestId") == cabecera and identificador_valido(cabecera)
        and datos.keys() <= {"codigo", "mensaje", "requestId", "detalles"}
        and isinstance(detalles, list)
        and all(
            isinstance(d, dict) and d.keys() == {"campo", "problema"}
            and all(isinstance(v, str) for v in d.values())
            for d in detalles
        )
    )


def salud_valida(r: Respuesta, disponible: bool) -> bool:
    datos = r.cuerpo if isinstance(r.cuerpo, dict) else {}
    return (
        r.estado == (200 if disponible else 503)
        and datos.get("estado") == ("disponible" if disponible else "no_disponible")
        and datos.get("baseDatos") == ("ok" if disponible else "error")
        and isinstance(datos.get("version"), str) and bool(datos["version"])
        and type(datos.get("tiempoActivoSeg")) is int and datos["tiempoActivoSeg"] >= 0
        and identificador_valido(r.cabeceras.get("x-request-id", ""))
    )


def verificar_rafaga(api: ClienteApi, salida: Salida) -> None:
    cantidad = 48
    for _ in range(3):
        inicio = Barrier(cantidad + 1, timeout=10)

        def pedir(ruta: str) -> Respuesta:
            inicio.wait()
            return api.enviar("GET", ruta, "equipo-4")

        with ThreadPoolExecutor(max_workers=cantidad + 1) as hilos:
            peticiones = [hilos.submit(pedir, "/activos?limit=1") for _ in range(cantidad)]
            lectura_salud = hilos.submit(pedir, "/health")
            respuestas = [f.result() for f in peticiones]
            salud = lectura_salud.result()
        rechazadas = [r for r in respuestas if r.estado == 429]
        salida.nota(f"Ráfaga con {cantidad} peticiones simultáneas: {dict(Counter(r.estado for r in respuestas))}")
        if rechazadas:
            break

    if rechazadas:
        salida.respuesta(rechazadas[0], 429, "Ejemplo de rechazo por admisión.")
        salida.nota(f"Retry-After: {rechazadas[0].cabeceras.get('retry-after', 'ausente')} segundos")
    salida.comprobar("HU-07 · Criterio 3", "429 SOBRECARGA con Retry-After entero en segundos", (
        bool(rechazadas) and all(
            error_valido(r, 429, "SOBRECARGA") and r.cabeceras.get("retry-after", "").isascii()
            and r.cabeceras["retry-after"].isdecimal()
            for r in rechazadas
        )
    ))
    salida.respuesta(salud, 200, "GET /health también se envió durante la ráfaga.")
    salida.comprobar("HU-07 · Criterio 3", "/health responde 200 durante la ráfaga", salud_valida(salud, True))


def registros_peticion(texto: str, ids: set[str]) -> list[dict[str, Any]]:
    registros = []
    for linea in texto.splitlines():
        inicio = linea.find("{")
        if inicio < 0:
            continue
        try:
            entrada = json.loads(linea[inicio:])
        except ValueError:
            continue
        if isinstance(entrada, dict) and entrada.get("requestId") in ids and entrada.get("msg") == "petición":
            registros.append(entrada)
    return registros
