"""Demo por criterios de aceptación: recorre una historia criterio por criterio.

    python -m scripts.demo.criterios --hu 01               # HU-INV-01: consultar plantas
    python -m scripts.demo.criterios --hu 02               # HU-INV-02: consultar activos
    python -m scripts.demo.criterios --hu 03               # HU-INV-03: registrar plantas y activos
    python -m scripts.demo.criterios --hu 04               # HU-INV-04: consulta por lote
    python -m scripts.demo.criterios --hu 05               # HU-INV-05: actualizar estados
    python -m scripts.demo.criterios --hu 06               # HU-INV-06: lotes en paralelo (compose)
    python -m scripts.demo.criterios --hu 06 --floci       # HU-INV-06 en Floci, carrera entre réplicas
    python -m scripts.demo.criterios --hu 07               # HU-INV-07: sobrecarga y fallas
    python -m scripts.demo.criterios --hu 08 --url http://inventario-voltrix.duckdns.org:7060 \
        --ssh ubuntu@inventario-voltrix.duckdns.org --ssh-llave llave.pem --floci
                                                           # HU-INV-08: EC2 y Floci
    python -m scripts.demo.criterios --hu 01 --solo 3,4    # solo algunos criterios
    python -m scripts.demo.criterios --hu 02 --url http://<ip-ec2>:8080 --sin-parar-bd

Cada criterio muestra su texto del backlog, el curl equivalente, la respuesta real del servicio
y, con el `docker compose` local, la evidencia en PostgreSQL. Termina con un resumen de ✓ y ✗.
Códigos de salida: 0 todo ✓, 1 alguna comprobación ✗, 2 no se pudo ejecutar.
"""

import argparse
import dataclasses
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from subprocess import TimeoutExpired
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from scripts.demo import estados, fiabilidad, infra
from scripts.demo.configuracion import Configuracion, configuracion_de, crear_parser
from scripts.demo.entorno import ApiReconfigurable, BaseDeDatos, DockerLocal, Entorno
from scripts.demo.equipos_falsos import (
    ClienteApi,
    EquipoFalso,
    Mantenimiento,
    Pronostico,
    Reportes,
    Telemetria,
)
from scripts.demo.salida import Respuesta, Salida

CORRECTO, COMPROBACION_FALLIDA, SIN_EJECUTAR = 0, 1, 2
CAMPOS_PLANTA = ("id", "nombre", "tipo", "clienteId", "capacidadInstaladaKw", "creadoEn")
TIPOS_ACTIVO = ("panel_solar", "turbina", "banco_baterias")
ESTADOS_ACTIVO = ("operativo", "en_mantenimiento", "fuera_de_servicio")
# Semilla db/semillas/001_catalogo.sql
TOTAL_PLANTAS, TOTAL_ACTIVOS = 80, 1270
PLANTAS_POR_TIPO = {"solar": 40, "eolica": 25, "hibrida": 15}
ESPERA_SALUD_S = 60


@dataclass
class Contexto:
    config: Configuracion
    salida: Salida
    api: ClienteApi
    entorno: Entorno
    solo: set[int]
    telemetria: Telemetria
    reportes: Reportes
    pronostico: Pronostico
    mantenimiento: Mantenimiento
    parar_bd: bool = True
    dormir: Callable[[float], None] = time.sleep
    ssh: infra.Ec2Ssh | None = None  # HU-INV-08: --ssh
    kubectl: infra.Kubectl | None = None  # HU-INV-08: --floci
    borrar_pod: bool = True  # HU-INV-08: --sin-borrar-pod

    def toca(self, criterio: int) -> bool:
        return not self.solo or criterio in self.solo

    def curl(self, metodo: str, ruta: str, equipo: str | None) -> None:
        """Muestra el curl equivalente, con `$DEMO_URL` para que se pueda copiar y pegar."""
        partes = [f'curl -s{"" if metodo == "GET" else f" -X {metodo}"} "$DEMO_URL{ruta}"']
        if equipo:
            partes.append(f'-H "X-Equipo-Consumidor: {equipo}"')
        self.salida.comando(" \\\n  ".join(partes), "curl equivalente")

    def http(
        self, equipo: EquipoFalso, metodo: str, ruta: str, esperado: int, significado: str
    ) -> tuple[Respuesta, bool]:
        self.curl(metodo, ruta, equipo.codigo)
        r = equipo.pedir(metodo, ruta)
        return r, self.salida.respuesta(r, esperado, significado)

    def evidencia_sql(self, escena: str, titulo: str, consulta: str, esperado: str) -> None:
        """Cuenta en PostgreSQL y lo compara con lo que respondió la API (omitido sin compose)."""
        if not self.entorno.disponible:
            self.salida.omitir(escena, f"evidencia en PostgreSQL: {titulo}", self.entorno.motivo)
            return
        self.salida.comando(self.entorno.texto_sql(consulta), "Evidencia en la base de datos")
        try:
            filas = self.sql(consulta)
        except RuntimeError as error:
            self.salida.comprobar(escena, f"evidencia en PostgreSQL: {error}", False)
            return
        valor = filas[0][0] if filas else "(sin filas)"
        self.salida.evidencia("PostgreSQL responde:", [valor])
        self.salida.comprobar(escena, f"PostgreSQL confirma {titulo} = {esperado}", valor == esperado)

    def sql(self, consulta: str) -> list[list[str]]:
        return self.entorno.sql(consulta)


# ---------------------------------------------------------------------------------------------
# Ayudas para leer las respuestas
# ---------------------------------------------------------------------------------------------
def _cuerpo(r: Respuesta) -> dict[str, Any]:
    return r.cuerpo if isinstance(r.cuerpo, dict) else {}


def _datos(r: Respuesta) -> list[dict[str, Any]]:
    datos = _cuerpo(r).get("datos")
    return datos if isinstance(datos, list) else []


def _ids(r: Respuesta) -> list[str]:
    return [str(x.get("id")) for x in _datos(r)]


def _ordenados(ids: list[str]) -> bool:
    return ids == sorted(ids)


def _todas(c: Contexto, base: str, **filtros: str) -> list[dict[str, Any]]:
    """Recorre todas las páginas (sin mostrarlas) para comparar contra el catálogo completo."""
    elementos: list[dict[str, Any]] = []
    offset = 0
    while True:
        consulta = "&".join(f"{k}={v}" for k, v in {**filtros, "limit": "200", "offset": str(offset)}.items())  # fmt: skip
        r = c.api.enviar("GET", f"{base}?{consulta}", "equipo-1")
        pagina = _datos(r)
        elementos.extend(pagina)
        offset += 200
        if r.estado != 200 or not pagina or offset >= int(_cuerpo(r).get("total", 0)):
            return elementos


def _comprobar_error(c: Contexto, escena: str, r: Respuesta, codigo: str, que: str) -> None:
    """El cuerpo de error del contrato: codigo, mensaje y requestId (igual al X-Request-Id)."""
    cuerpo = _cuerpo(r)
    cabecera = r.cabeceras.get("x-request-id", "")
    completo = (
        cuerpo.get("codigo") == codigo
        and bool(cuerpo.get("mensaje"))
        and bool(cuerpo.get("requestId"))
        and cuerpo.get("requestId") == cabecera
    )
    c.salida.comprobar(escena, f"{que} → {r.estado} {codigo} con mensaje y requestId", completo and r.estado == {"SOLICITUD_INVALIDA": 400, "LOTE_FUERA_DE_RANGO": 400, "IDS_REPETIDOS": 400, "NO_ENCONTRADO": 404, "NO_DISPONIBLE": 503}[codigo])  # fmt: skip


def _pagina_por_defecto(c: Contexto, escena: str, r: Respuesta, total: int) -> None:
    cuerpo, ids = _cuerpo(r), _ids(r)
    s = c.salida
    s.comprobar(escena, f"trae {len(ids)} elementos (máximo 50)", 0 < len(ids) <= 50)
    s.comprobar(escena, "ordenados por id", _ordenados(ids))
    s.comprobar(escena, f"total = {cuerpo.get('total')} (se esperaba {total})", cuerpo.get("total") == total)  # fmt: skip
    s.comprobar(
        escena,
        f"limit = {cuerpo.get('limit')} y offset = {cuerpo.get('offset')} (se esperaba 50 y 0)",
        cuerpo.get("limit") == 50 and cuerpo.get("offset") == 0,
    )


def _paginacion(c: Contexto, escena: str, equipo: EquipoFalso, base: str, total: int) -> None:
    """Reglas comunes de limit y offset (HU-INV-01 criterio 3 y HU-INV-02 criterio 4)."""
    s = c.salida
    completo = [str(x.get("id")) for x in _todas(c, base)]
    for limite, offset in ((1, 0), (10, 20), (200, 0), (200, total - 5)):
        ruta = f"{base}?limit={limite}&offset={offset}"
        r, ok = c.http(equipo, "GET", ruta, 200, f"Página de hasta {limite} elementos desde la posición {offset}.")  # fmt: skip
        cuerpo, ids = _cuerpo(r), _ids(r)
        esperado = completo[offset : offset + limite]
        s.comprobar(
            escena,
            f"limit={limite}&offset={offset}: devuelve limit {cuerpo.get('limit')}, offset "
            f"{cuerpo.get('offset')} y {len(ids)} elementos (se esperaban {len(esperado)})",
            ok and cuerpo.get("limit") == limite and cuerpo.get("offset") == offset
            and ids == esperado and cuerpo.get("total") == total,
        )  # fmt: skip
    offset = total + 100
    r, ok = c.http(equipo, "GET", f"{base}?offset={offset}", 200, "Más allá del final: página vacía, no es un error.")  # fmt: skip
    cuerpo = _cuerpo(r)
    s.comprobar(
        escena,
        f"offset={offset} (> total {total}) → 200 con datos: [] y total {cuerpo.get('total')}",
        ok and cuerpo.get("datos") == [] and cuerpo.get("total") == total
        and cuerpo.get("offset") == offset,
    )  # fmt: skip


def _invalidos(c: Contexto, escena: str, equipo: EquipoFalso, casos: list[tuple[str, str]]) -> None:
    for ruta, que in casos:
        r, _ = c.http(equipo, "GET", ruta, 400, f"Rechazado: {que}.")
        _comprobar_error(c, escena, r, "SOLICITUD_INVALIDA", ruta)


def _esperar_salud(c: Contexto) -> bool:
    """Espera a que /health vuelva a 200 (la API recupera la conexión con PostgreSQL)."""
    limite = time.monotonic() + ESPERA_SALUD_S
    while time.monotonic() < limite:
        try:
            if c.api.enviar("GET", "/health").estado == 200:
                return True
        except httpx.TransportError:
            pass
        c.dormir(1)
    return False


def _bd_caida(c: Contexto, escena: str, numero: int, texto: str, rutas: list[tuple[EquipoFalso, str]]) -> None:  # fmt: skip
    """Detiene `db`, comprueba 503 NO_DISPONIBLE y SIEMPRE vuelve a iniciarla (en un finally)."""
    s = c.salida
    s.criterio(numero, texto)
    if not c.parar_bd:
        s.omitir(escena, "503 NO_DISPONIBLE con PostgreSQL caído", "se pidió --sin-parar-bd")
        return
    if not c.entorno.disponible:
        s.omitir(escena, "503 NO_DISPONIBLE con PostgreSQL caído", c.entorno.motivo)
        return
    s.nota("Falla provocada: se detiene PostgreSQL un momento.")
    s.comando(c.entorno.texto("stop", "db"), "Comando")
    if not c.entorno.parar_bd():
        s.comprobar(escena, "se pudo detener la base de datos", False)
        return
    vuelve = salud = False
    try:
        for equipo, ruta in rutas:
            r, _ = c.http(equipo, "GET", ruta, 503, "Sin base de datos: respuesta controlada, sin detalles internos.")  # fmt: skip
            _comprobar_error(c, escena, r, "NO_DISPONIBLE", f"GET {ruta} con la BD caída")
        r = c.api.enviar("GET", "/health")
        s.nota(f"GET /health con la BD caída → {r.estado} {_cuerpo(r)}")
    finally:
        s.nota("Se vuelve a iniciar PostgreSQL y se espera a que /health responda 200.")
        s.comando(c.entorno.texto("start", "db"), "Comando")
        vuelve = c.entorno.iniciar_bd()
        salud = vuelve and _esperar_salud(c)
    s.comprobar(escena, "PostgreSQL volvió a iniciar", vuelve)
    s.comprobar(escena, "GET /health volvió a 200", salud)
    equipo, ruta = rutas[0]
    r, ok = c.http(equipo, "GET", ruta, 200, "Con la base de vuelta, el servicio se recupera solo.")
    s.comprobar(escena, f"GET {ruta} vuelve a responder 200", ok)


# ---------------------------------------------------------------------------------------------
# HU-INV-01 · Consultar plantas
# ---------------------------------------------------------------------------------------------
def hu_01(c: Contexto) -> None:
    s = c.salida
    s.titulo("HU-INV-01 · Consultar el catálogo de plantas")
    s.nota("Como Reportes o Pronóstico requiero listar y consultar las plantas registradas,")
    s.nota("para conocer su tipo, cliente y capacidad sin mantener una copia propia.")
    if not c.entorno.disponible:
        s.nota(f"Sin el docker compose local se omite la evidencia en BD ({c.entorno.motivo}).")
    rep, pro = c.reportes, c.pronostico

    if c.toca(1):
        e = "HU-01 · Criterio 1"
        s.criterio(1, "Dado que el catálogo tiene plantas, cuando un consumidor envía GET /plantas sin "
                   "parámetros, entonces responde 200 con como máximo 50 plantas ordenadas por id, "
                   "total = 80, limit 50 y offset 0, y cada planta trae id, nombre, tipo, clienteId, "
                   "capacidadInstaladaKw y creadoEn.")  # fmt: skip
        r, ok = c.http(rep, "GET", "/plantas", 200, "Primera página del catálogo de plantas.")
        s.comprobar(e, "responde 200", ok)
        _pagina_por_defecto(c, e, r, TOTAL_PLANTAS)
        faltan = sorted({k for p in _datos(r) for k in CAMPOS_PLANTA if k not in p})
        s.comprobar(e, f"cada planta trae {', '.join(CAMPOS_PLANTA)}" + (f" (faltan: {', '.join(faltan)})" if faltan else ""), bool(_datos(r)) and not faltan)  # fmt: skip
        c.evidencia_sql(e, "el total de plantas", "select count(*) from plantas", str(TOTAL_PLANTAS))
        s.pausa()

    if c.toca(2):
        e = "HU-01 · Criterio 2"
        s.criterio(2, "Dado que se envían los filtros tipo y clienteId, cuando se combinan, entonces se "
                   "aplican con AND y total cuenta solo las plantas filtradas (solar 40, eolica 25, "
                   "hibrida 15).")  # fmt: skip
        for tipo, esperado in PLANTAS_POR_TIPO.items():
            r, ok = c.http(rep, "GET", f"/plantas?tipo={tipo}", 200, f"Solo plantas de tipo {tipo}.")
            total = _cuerpo(r).get("total")
            s.comprobar(e, f"tipo={tipo}: total {total} (se esperaba {esperado}) y todas son {tipo}", ok and total == esperado and all(p.get("tipo") == tipo for p in _datos(r)))  # fmt: skip
        todas = _todas(c, "/plantas")
        for tipo, cliente in (("solar", "CLI-DEMO-01"), ("eolica", "CLI-COOP-01")):
            esperado = sum(1 for p in todas if p.get("tipo") == tipo and p.get("clienteId") == cliente)  # fmt: skip
            del_cliente = sum(1 for p in todas if p.get("clienteId") == cliente)
            r, ok = c.http(pro, "GET", f"/plantas?tipo={tipo}&clienteId={cliente}", 200, f"Plantas {tipo} Y del cliente {cliente}.")  # fmt: skip
            total = _cuerpo(r).get("total")
            s.comprobar(
                e,
                f"tipo={tipo} AND clienteId={cliente}: total {total} (se esperaba {esperado}; el "
                f"cliente tiene {del_cliente} en total)",
                ok and total == esperado and esperado < del_cliente
                and all(p.get("tipo") == tipo and p.get("clienteId") == cliente for p in _datos(r)),
            )  # fmt: skip
            c.evidencia_sql(e, f"plantas {tipo} de {cliente}", f"select count(*) from plantas where tipo = '{tipo}' and cliente_id = '{cliente}'", str(esperado))  # fmt: skip
        s.pausa()

    if c.toca(3):
        e = "HU-01 · Criterio 3"
        s.criterio(3, "Dado que se envían limit (1 a 200) y offset (≥ 0), cuando la API responde, "
                   "entonces respeta y devuelve ambos valores; un offset mayor que total responde 200 "
                   "con datos: [].")  # fmt: skip
        _paginacion(c, e, rep, "/plantas", TOTAL_PLANTAS)
        s.pausa()

    if c.toca(4):
        e = "HU-01 · Criterio 4"
        s.criterio(4, "Dado que un parámetro es inválido (tipo=nuclear, limit=0, 201 o abc, offset=-1, "
                   "clienteId fuera de patrón), cuando la API lo valida, entonces responde 400 "
                   "SOLICITUD_INVALIDA con mensaje y requestId.")  # fmt: skip
        _invalidos(c, e, rep, [
            ("/plantas?tipo=", "tipo vacío"),
            ("/plantas?clienteId=", "clienteId vacío"),
            ("/plantas?tipo=nuclear", "tipo fuera del catálogo (solar, eolica, hibrida)"),
            ("/plantas?limit=0", "limit menor que 1"),
            ("/plantas?limit=201", "limit mayor que 200"),
            ("/plantas?limit=abc", "limit no es un número"),
            ("/plantas?offset=-1", "offset negativo"),
            ("/plantas?clienteId=CLI.COOP", "clienteId con un carácter fuera de ^[A-Za-z0-9_-]+$"),
            (f"/plantas?clienteId={'C' * 65}", "clienteId de más de 64 caracteres"),
        ])  # fmt: skip
        s.pausa()

    if c.toca(5):
        e = "HU-01 · Criterio 5"
        s.criterio(5, "Dado que la planta existe, cuando se envía GET /plantas/PL-001, entonces responde "
                   "200 con resumen (totalActivos, porTipo, porEstado) coherente con "
                   "GET /activos?plantaId=PL-001.")  # fmt: skip
        r, ok = c.http(pro, "GET", "/plantas/PL-001", 200, "Detalle de la planta con el resumen de sus activos.")  # fmt: skip
        resumen = _cuerpo(r).get("resumen") or {}
        s.comprobar(e, "responde 200 con id PL-001 y resumen", ok and _cuerpo(r).get("id") == "PL-001" and bool(resumen))  # fmt: skip
        ra, ok_a = c.http(pro, "GET", "/activos?plantaId=PL-001&limit=200", 200, "Los activos de la misma planta, para contrastar.")  # fmt: skip
        activos = _datos(ra)
        por_tipo = {t: sum(1 for a in activos if a.get("tipo") == t) for t in TIPOS_ACTIVO}
        por_estado = {x: sum(1 for a in activos if a.get("estado") == x) for x in ESTADOS_ACTIVO}
        s.evidencia("Contados a partir de GET /activos?plantaId=PL-001:", [
            f"total {_cuerpo(ra).get('total')}  ·  porTipo {por_tipo}", f"porEstado {por_estado}",
        ])  # fmt: skip
        s.comprobar(e, f"totalActivos {resumen.get('totalActivos')} = total de activos {_cuerpo(ra).get('total')} (22 en la semilla)", ok_a and resumen.get("totalActivos") == _cuerpo(ra).get("total") == len(activos) == 22)  # fmt: skip
        s.comprobar(e, f"porTipo coincide {resumen.get('porTipo')}", resumen.get("porTipo") == por_tipo)
        s.comprobar(e, f"porEstado coincide {resumen.get('porEstado')}", resumen.get("porEstado") == por_estado)  # fmt: skip
        s.pausa()

    if c.toca(6):
        e = "HU-01 · Criterio 6"
        s.criterio(6, "Dado que la planta no existe, cuando se envía GET /plantas/PL-999, entonces "
                   "responde 404 NO_ENCONTRADO.")  # fmt: skip
        r, _ = c.http(pro, "GET", "/plantas/PL-999", 404, "La planta no está en el catálogo.")
        _comprobar_error(c, e, r, "NO_ENCONTRADO", "GET /plantas/PL-999")
        s.pausa()

    if c.toca(7):
        _bd_caida(c, "HU-01 · Criterio 7", 7,
                  "Dado que PostgreSQL no está disponible, cuando se consulta GET /plantas o "
                  "GET /plantas/{plantaId}, entonces responde 503 NO_DISPONIBLE.",
                  [(rep, "/plantas"), (pro, "/plantas/PL-001")])  # fmt: skip
        s.pausa()


# ---------------------------------------------------------------------------------------------
# HU-INV-02 · Consultar activos
# ---------------------------------------------------------------------------------------------
def hu_02(c: Contexto) -> None:
    s = c.salida
    s.titulo("HU-INV-02 · Consultar el catálogo de activos")
    s.nota("Como Telemetría, Reportes, Pronóstico o Mantenimiento requiero listar y consultar los")
    s.nota("activos físicos con su estado vigente, filtrando por planta, tipo y estado.")
    if not c.entorno.disponible:
        s.nota(f"Sin el docker compose local se omite la evidencia en BD ({c.entorno.motivo}).")
    rep, man, tel = c.reportes, c.mantenimiento, c.telemetria

    if c.toca(1):
        e = "HU-02 · Criterio 1"
        s.criterio(1, "Dado que el catálogo tiene activos, cuando se envía GET /activos sin parámetros, "
                   "entonces responde 200 con como máximo 50 activos ordenados por id y total = 1270.")  # fmt: skip
        r, ok = c.http(rep, "GET", "/activos", 200, "Primera página del catálogo de activos.")
        s.comprobar(e, "responde 200", ok)
        _pagina_por_defecto(c, e, r, TOTAL_ACTIVOS)
        c.evidencia_sql(e, "el total de activos", "select count(*) from activos", str(TOTAL_ACTIVOS))
        s.pausa()

    if c.toca(2):
        e = "HU-02 · Criterio 2"
        s.criterio(2, "Dado que se filtra por planta, cuando se envía GET /activos?plantaId=PL-001, "
                   "entonces solo devuelve activos de PL-001 (22) y todos los id empiezan por PL-001-.")  # fmt: skip
        r, ok = c.http(rep, "GET", "/activos?plantaId=PL-001", 200, "Los activos de la planta PL-001.")  # fmt: skip
        datos, total = _datos(r), _cuerpo(r).get("total")
        s.comprobar(e, f"total {total} y {len(datos)} activos (se esperaban 22)", ok and total == 22 and len(datos) == 22)  # fmt: skip
        s.comprobar(e, "todos los id empiezan por PL-001- y su plantaId es PL-001", bool(datos) and all(str(a.get("id")).startswith("PL-001-") and a.get("plantaId") == "PL-001" for a in datos))  # fmt: skip
        c.evidencia_sql(e, "los activos de PL-001", "select count(*) from activos where planta_id = 'PL-001'", "22")  # fmt: skip
        s.pausa()

    if c.toca(3):
        e = "HU-02 · Criterio 3"
        s.criterio(3, "Dado que se envían plantaId, tipo y estado, cuando se combinan, entonces se "
                   "aplican con AND (PL-002 & turbina & en_mantenimiento → 1; estado=en_mantenimiento → 2).")  # fmt: skip
        casos = [
            ({"plantaId": "PL-002", "tipo": "turbina", "estado": "en_mantenimiento"}, 1),
            ({"estado": "en_mantenimiento"}, 2),
            ({"plantaId": "PL-002", "tipo": "turbina"}, 4),
            ({"plantaId": "PL-002", "estado": "en_mantenimiento", "tipo": "banco_baterias"}, 0),
        ]
        for filtros, esperado in casos:
            consulta = "&".join(f"{k}={v}" for k, v in filtros.items())
            r, ok = c.http(man, "GET", f"/activos?{consulta}", 200, f"Activos que cumplen todos los filtros a la vez ({consulta}).")  # fmt: skip
            total, datos = _cuerpo(r).get("total"), _datos(r)
            cumplen = all(a.get(k) == v for a in datos for k, v in filtros.items())
            s.comprobar(e, f"{consulta}: total {total} (se esperaba {esperado}) y cada activo cumple todos los filtros", ok and total == esperado == len(datos) and cumplen)  # fmt: skip
        c.evidencia_sql(e, "los activos en mantenimiento", "select string_agg(id, ',' order by id) from activos where estado = 'en_mantenimiento'", "PL-002-TB-01,PL-003-PS-01")  # fmt: skip
        s.pausa()

    if c.toca(4):
        e = "HU-02 · Criterio 4"
        s.criterio(4, "Dado que se envían limit (1 a 200) y offset (≥ 0), cuando la API responde, "
                   "entonces aplica las mismas reglas que HU-INV-01.")  # fmt: skip
        _paginacion(c, e, rep, "/activos", TOTAL_ACTIVOS)
        s.pausa()

    if c.toca(5):
        e = "HU-02 · Criterio 5"
        s.criterio(5, "Dado que un filtro es inválido (tipo=reactor, estado=roto, limit=500, plantaId "
                   "fuera de patrón), cuando la API lo valida, entonces responde 400 SOLICITUD_INVALIDA.")  # fmt: skip
        _invalidos(c, e, man, [
            ("/activos?tipo=reactor", "tipo fuera del catálogo (panel_solar, turbina, banco_baterias)"),
            ("/activos?estado=roto", "estado fuera del catálogo"),
            ("/activos?limit=500", "limit mayor que 200"),
            ("/activos?plantaId=PL.001", "plantaId con un carácter fuera de ^[A-Za-z0-9_-]+$"),
        ])  # fmt: skip
        s.pausa()

    if c.toca(6):
        e = "HU-02 · Criterio 6"
        s.criterio(6, "Dado que el activo existe, cuando se envía GET /activos/PL-001-PS-07, entonces "
                   "responde 200 con plantaId = PL-001.")  # fmt: skip
        r, ok = c.http(tel, "GET", "/activos/PL-001-PS-07", 200, "El activo con su estado vigente.")
        cuerpo = _cuerpo(r)
        s.comprobar(e, f"id {cuerpo.get('id')}, plantaId {cuerpo.get('plantaId')}, tipo {cuerpo.get('tipo')}, estado {cuerpo.get('estado')}", ok and cuerpo.get("id") == "PL-001-PS-07" and cuerpo.get("plantaId") == "PL-001")  # fmt: skip
        c.evidencia_sql(e, "la planta de PL-001-PS-07", "select planta_id from activos where id = 'PL-001-PS-07'", "PL-001")  # fmt: skip
        s.pausa()

    if c.toca(7):
        e = "HU-02 · Criterio 7"
        s.criterio(7, "Dado que el activo no existe, cuando se envía GET /activos/PL-001-PS-99, "
                   "entonces responde 404 NO_ENCONTRADO.")  # fmt: skip
        r, _ = c.http(tel, "GET", "/activos/PL-001-PS-99", 404, "El activo no está en el catálogo.")
        _comprobar_error(c, e, r, "NO_ENCONTRADO", "GET /activos/PL-001-PS-99")
        s.pausa()

    if c.toca(8):
        _bd_caida(c, "HU-02 · Criterio 8", 8,
                  "Dado que PostgreSQL no está disponible, cuando se consulta GET /activos o "
                  "GET /activos/{id}, entonces responde 503 NO_DISPONIBLE.",
                  [(rep, "/activos"), (tel, "/activos/PL-001-PS-07")])  # fmt: skip
        s.pausa()


def hu_03(c: Contexto) -> None:
    s = c.salida
    escena = "HU-INV-03"
    s.escena(3, "Registrar plantas y activos", "Las altas se leen de inmediato en el catálogo.")
    prefijo = f"DEMO-03-{uuid4().hex[:12]}"
    planta = {"id": prefijo, "nombre": "Planta demo", "tipo": "hibrida", "clienteId": "CLI-DEMO"}
    declarada = dict(planta, id=f"{prefijo}-FIJA", municipio="Jamundí", capacidadInstaladaKw=120.5)
    panel = {"id": f"{prefijo}-P", "plantaId": prefijo, "tipo": "panel_solar", "capacidadNominalKw": 2.5}
    turbina = dict(panel, id=f"{prefijo}-T", tipo="turbina", capacidadNominalKw=10)
    bateria = dict(panel, id=f"{prefijo}-B", tipo="banco_baterias", capacidadNominalKw=30)
    ruta_planta = f"/plantas/{prefijo}"
    ruta_panel = f"/activos/{panel['id']}"

    def pedir(
        metodo: str, ruta: str, esperado: int, descripcion: str,
        cuerpo: dict[str, Any] | None = None, crudo: str | None = None,
    ) -> Respuesta:
        s.solicitud("Operador de Voltrix", metodo, ruta, cuerpo)
        if crudo is not None:
            s.nota(f"Cuerpo crudo de {len(crudo)} bytes: {crudo[:80]!r}")
        r = c.api.enviar(metodo, ruta, "equipo-1", cuerpo, contenido_crudo=crudo)
        s.comprobar(escena, descripcion, s.respuesta(r, esperado, descripcion))
        return r

    def marca_valida(valor: Any) -> bool:
        if not isinstance(valor, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})", valor
        ):
            return False
        try:
            return datetime.fromisoformat(valor).tzinfo is not None
        except ValueError:
            return False

    if c.toca(1):
        s.criterio(1, "Alta de planta con 201, Location y creadoEn generado por el servidor.")
        r = pedir("POST", "/plantas", 201, "Registra una planta con capacidad declarada.", declarada)
        cuerpo = _cuerpo(r)
        s.comprobar(escena, "Devuelve los campos enviados, Location y creadoEn RFC 3339.",
                    all(cuerpo.get(k) == v for k, v in declarada.items())
                    and r.cabeceras.get("location") == f"/plantas/{declarada['id']}"
                    and marca_valida(cuerpo.get("creadoEn")))

    if any(c.toca(n) for n in (2, 3, 4, 6, 8)):
        pedir("POST", "/plantas", 201, "Prepara una planta sin capacidad declarada.", planta)

    if c.toca(2):
        s.criterio(2, "La capacidad omitida comienza en 0 y suma paneles y turbinas.")
        inicial = pedir("GET", ruta_planta, 200, "Consulta la planta sin activos.")
        s.comprobar(escena, "La capacidad inicial es 0 kW.", _cuerpo(inicial).get("capacidadInstaladaKw") == 0)
        for activo in (turbina, bateria):
            pedir("POST", "/activos", 201, f"Registra {activo['tipo']}.", activo)
        alta = pedir("POST", "/activos", 201, "Registra el panel.", dict(panel, fechaInstalacion="2026-12-03"))
        r = pedir("GET", ruta_planta, 200, "Consulta la capacidad con los tres tipos de activo.")
        s.comprobar(escena, "2,5 kW del panel + 10 kW de la turbina = 12,5 kW.", _cuerpo(r).get("capacidadInstaladaKw") == 12.5)

    if c.toca(3):
        s.criterio(3, "Una planta duplicada devuelve 409 y conserva el registro original.")
        antes = pedir("GET", ruta_planta, 200, "Lee el registro original.")
        r = pedir("POST", "/plantas", 409, "Reintenta con el mismo id.", dict(planta, nombre="Otro nombre"))
        despues = pedir("GET", ruta_planta, 200, "Vuelve a leer el registro original.")
        s.comprobar(escena, "DUPLICADO y la planta conserva todos sus campos.",
                    _cuerpo(r).get("codigo") == "DUPLICADO" and _cuerpo(antes) == _cuerpo(despues))

    if c.toca(4):
        s.criterio(4, "Alta de activo con estado operativo por defecto, 201 y Location.")
    if not c.toca(2) and any(c.toca(n) for n in (4, 6, 8)):
        alta = pedir("POST", "/activos", 201, "Registra el panel.", dict(panel, fechaInstalacion="2026-12-03"))
    if c.toca(4):
        cuerpo = _cuerpo(alta)
        s.comprobar(escena, "El alta del panel devuelve datos, estado operativo, Location y actualizadoEn RFC 3339.",
                    alta.estado == 201 and all(cuerpo.get(k) == v for k, v in panel.items())
                    and cuerpo.get("fechaInstalacion") == "2026-12-03"
                    and cuerpo.get("estado") == "operativo" and alta.cabeceras.get("location") == ruta_panel
                    and marca_valida(cuerpo.get("actualizadoEn")))

    if c.toca(5):
        s.criterio(5, "Un activo de una planta inexistente devuelve 422 y no se guarda.")
        invalido = dict(panel, id=f"{prefijo}-HUERFANO", plantaId=f"{prefijo}-AUSENTE")
        r = pedir("POST", "/activos", 422, "Rechaza una planta desconocida.", invalido)
        s.comprobar(escena, "Devuelve PLANTA_DESCONOCIDA.", _cuerpo(r).get("codigo") == "PLANTA_DESCONOCIDA")
        pedir("GET", f"/activos/{invalido['id']}", 404, "El activo rechazado no existe.")

    if c.toca(6):
        s.criterio(6, "Un activo duplicado devuelve 409 y conserva el original.")
        r = pedir("POST", "/activos", 409, "Reintenta el mismo id con otra capacidad.", dict(panel, capacidadNominalKw=99))
        despues = pedir("GET", ruta_panel, 200, "Lee el panel original.")
        s.comprobar(escena, "DUPLICADO y el panel no cambia.",
                    _cuerpo(r).get("codigo") == "DUPLICADO" and _cuerpo(alta) == _cuerpo(despues))

    if c.toca(7):
        s.criterio(7, "Cuerpos inválidos devuelven 400 con detalles y no se guardan.")
        candidata = dict(planta, id=f"{prefijo}-INVALIDA")
        activo = dict(panel, id=f"{prefijo}-INVALIDO")
        casos = (
            ("/plantas", "JSON mal formado", None, json.dumps(candidata)[:-1]),
            ("/plantas", "Campo obligatorio ausente", {k: v for k, v in candidata.items() if k != "nombre"}, None),
            ("/plantas", "Tipo fuera del enum", dict(candidata, tipo="nuclear"), None),
            ("/plantas", "Campo extra", dict(candidata, color="rojo"), None),
            ("/plantas", "Cuerpo mayor a 64 KiB", None, json.dumps(candidata) + " " * 65536),
            ("/activos", "Capacidad nominal no positiva", dict(activo, capacidadNominalKw=0), None),
        )
        for ruta, descripcion, cuerpo, crudo in casos:
            r = pedir("POST", ruta, 400, descripcion, cuerpo, crudo)
            error = _cuerpo(r)
            detalles = error.get("detalles") or []
            s.comprobar(escena, f"{descripcion}: SOLICITUD_INVALIDA con campo y problema.",
                        error.get("codigo") == "SOLICITUD_INVALIDA" and bool(detalles)
                        and all(isinstance(d, dict) and d.get("campo") and d.get("problema") for d in detalles))
        pedir("GET", f"/plantas/{candidata['id']}", 404, "La planta inválida no existe.")
        pedir("GET", f"/activos/{activo['id']}", 404, "El activo inválido no existe.")

    if c.toca(8):
        s.criterio(8, "Los recursos se leen de inmediato y el resumen cuenta los activos.")
        detalle = pedir("GET", ruta_planta, 200, "Consulta la planta.")
        r = pedir("GET", ruta_panel, 200, "Consulta el panel.")
        listado = pedir("GET", f"/activos?plantaId={prefijo}", 200, "Lista los activos de la planta.")
        esperados = [panel, turbina, bateria] if c.toca(2) else [panel]
        resumen = _cuerpo(detalle).get("resumen") or {}
        s.comprobar(escena, "El detalle y listado incluyen los recursos y el resumen coincide.",
                    _cuerpo(detalle).get("id") == prefijo and _cuerpo(r) == _cuerpo(alta)
                    and set(_ids(listado)) == {a["id"] for a in esperados}
                    and resumen.get("totalActivos") == len(esperados)
                    and all(resumen.get("porTipo", {}).get(a["tipo"]) == 1 for a in esperados))

    # Sin borrarlos, --hu todas dejaría 3 activos de más y HU-08 vería un total distinto de 1270.
    if c.entorno.disponible:
        c.entorno.sql(f"""
            BEGIN;
            DELETE FROM activos WHERE planta_id LIKE '{prefijo}%';
            DELETE FROM plantas WHERE id LIKE '{prefijo}%';
            COMMIT;
        """)
        s.nota(f"Los recursos de demo ({prefijo}*) se borraron de la BD al terminar.")
    else:
        s.nota(f"Los recursos de demo usan el prefijo {prefijo}; sin acceso a la BD quedan en el catálogo.")
    s.pausa()


# ---------------------------------------------------------------------------------------------
# HU-INV-04 · Validar un lote de activos en una sola llamada
# ---------------------------------------------------------------------------------------------
RUTA_CONSULTA = "/activos/consulta"
MAX_IDS_CONSULTA = 200  # domain.MaxIDsConsulta
# Línea de log de PostgreSQL (log_line_prefix por defecto «%m [%p] »): fecha, hora y zona.
_INICIO_LOG_PG = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")


def _resumir_ids(cuerpo: Any) -> Any:
    """Para mostrar: un lote largo se resume en cantidad, primero y último."""
    ids = cuerpo.get("ids") if isinstance(cuerpo, dict) else None
    if isinstance(ids, list) and len(ids) > 12:
        return {**cuerpo, "ids": f"[{len(ids)} ids: {ids[0]}, {ids[1]} … {ids[-1]}]"}
    return cuerpo


def _curl_lote(c: Contexto, quien: EquipoFalso, cuerpo: Any) -> None:
    datos = json.dumps(_resumir_ids(cuerpo), ensure_ascii=False)
    c.salida.comando(
        f'curl -s -X POST "$DEMO_URL{RUTA_CONSULTA}" \\\n  -H "X-Equipo-Consumidor: {quien.codigo}" '
        f"\\\n  -H 'Content-Type: application/json' -d '{datos}'",
        "curl equivalente",
    )


def _pedir_lote(
    c: Contexto, quien: EquipoFalso, cuerpo: Any, esperado: int, significado: str
) -> tuple[Respuesta, bool]:
    """POST /activos/consulta con el curl equivalente; un lote largo se muestra resumido."""
    _curl_lote(c, quien, cuerpo)
    c.salida.solicitud(quien.etiqueta, "POST", RUTA_CONSULTA, _resumir_ids(cuerpo))
    r = c.api.enviar("POST", RUTA_CONSULTA, quien.codigo, cuerpo)
    return r, c.salida.respuesta(r, esperado, significado)


def _encontrados(r: Respuesta) -> list[str]:
    lista = _cuerpo(r).get("encontrados")
    return [str(a.get("id")) for a in lista] if isinstance(lista, list) else []


def _desconocidos(r: Respuesta) -> list[str]:
    lista = _cuerpo(r).get("desconocidos")
    return [str(x) for x in lista] if isinstance(lista, list) else []


def _ids_existentes(c: Contexto, cuantos: int) -> list[str]:
    """Ids reales del catálogo (sin mostrar la petición), en un orden distinto al de la BD."""
    r = c.api.enviar("GET", f"/activos?limit={cuantos}", "equipo-1")
    ids = _ids(r)
    # Intercalados desde los extremos: el orden pedido no coincide con el de la llave primaria,
    # así se nota si la API devolviera los activos en el orden de PostgreSQL.
    return [ids[i // 2] if i % 2 == 0 else ids[-(i // 2) - 1] for i in range(len(ids))]


def _entradas_log_pg(texto: str) -> list[str]:
    """Une las líneas de continuación (la consulta ocupa varias) en una entrada por mensaje."""
    entradas: list[str] = []
    for linea in texto.splitlines():
        linea = linea.split("| ", 1)[1] if "| " in linea[:40] else linea
        if _INICIO_LOG_PG.match(linea) or not entradas:
            entradas.append(linea)
        else:
            entradas[-1] += " " + linea.strip()
    return entradas


def _consultas_entre_marcas(texto: str, inicio: str, fin: str) -> list[str] | None:
    """Las sentencias ejecutadas por la API entre dos marcas de psql (None si falta alguna)."""
    entradas = _entradas_log_pg(texto)
    posiciones = [i for i, e in enumerate(entradas) if inicio in e or fin in e]
    if len(posiciones) < 2:
        return None
    entre = entradas[posiciones[0] + 1 : posiciones[-1]]
    return [e.split("LOG:", 1)[1].strip() for e in entre if "LOG:  execute" in e or "LOG:  statement" in e]


def _contar_consultas(c: Contexto, quien: EquipoFalso, e: str, ids: list[str]) -> Respuesta | None:
    """Activa log_statement=all un momento, envía el lote y cuenta las consultas entre marcas."""
    s = c.salida
    marca = uuid4().hex[:8]
    inicio, fin = f"hu04-inicio-{marca}", f"hu04-fin-{marca}"
    desde = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 5))
    s.nota("Se activa log_statement = 'all' en PostgreSQL solo durante esta petición (ALTER SYSTEM")
    s.nota("y pg_reload_conf, sin reiniciar) y se marca el log antes y después con psql.")
    s.comando(c.entorno.texto_sql("ALTER SYSTEM SET log_statement = 'all'; SELECT pg_reload_conf();"), "Activar el log de sentencias")  # fmt: skip
    r: Respuesta | None = None
    try:
        c.sql("ALTER SYSTEM SET log_statement = 'all';\nSELECT pg_reload_conf();")
        c.dormir(1)  # el SIGHUP llega a las conexiones del pool antes de su próxima consulta
        c.sql(f"SELECT '{inicio}';")
        r, _ = _pedir_lote(c, quien, {"ids": ids}, 200, f"Lote de {len(ids)} ids que existen.")
        c.sql(f"SELECT '{fin}';")
        consultas = None
        for _ in range(10):  # docker compose logs puede tardar un instante en tener la marca final
            consultas = _consultas_entre_marcas(c.entorno.registros_bd(desde), inicio, fin)
            if consultas is not None:
                break
            c.dormir(0.5)
    except (OSError, RuntimeError, TimeoutExpired) as error:
        s.comprobar(e, f"No se pudo leer el log de PostgreSQL: {error}", False)
        return r
    finally:
        s.comando(c.entorno.texto_sql("ALTER SYSTEM RESET log_statement; SELECT pg_reload_conf();"), "Restaurar la configuración")  # fmt: skip
        try:
            c.sql("ALTER SYSTEM RESET log_statement;\nSELECT pg_reload_conf();")
        except RuntimeError as error:
            s.comprobar(e, f"No se pudo restaurar log_statement: {error}", False)
    s.comando(c.entorno.texto("logs", "--no-color", "--since", desde, "db"), "Log de PostgreSQL entre las marcas")  # fmt: skip
    if consultas is None:
        s.comprobar(e, "el log de PostgreSQL tiene las dos marcas de la corrida", False)
        return r
    s.evidencia(f"Sentencias de la API entre {inicio} y {fin}", [x[:150] for x in consultas] or ["(ninguna)"])  # fmt: skip
    a_activos = [x for x in consultas if "activos" in x.lower()]
    texto = f"PostgreSQL registró {len(a_activos)} consulta(s) a activos para {len(ids)} ids (se esperaba 1, con id = ANY($1))"  # fmt: skip
    s.comprobar(e, texto, len(a_activos) == 1 and "any($1)" in a_activos[0].lower().replace(" ", ""))
    return r


def _registro_api(c: Contexto, e: str, request_id: str) -> list[dict[str, Any]] | None:
    """La línea de log de la API para un requestId: del compose local o de la EC2 por --ssh."""
    s = c.salida
    if c.entorno.disponible:
        s.comando(c.entorno.texto("logs", "--no-color", "--tail", "2000", "api"), "Registros de la API")
        for _ in range(10):
            try:
                registros = fiabilidad.registros_peticion(c.entorno.registros(), {request_id})
            except (OSError, TimeoutExpired) as error:
                s.comprobar(e, f"No se pudieron leer los logs de la API: {error}", False)
                return None
            if registros:
                return registros
            c.dormir(0.5)
        return []
    if c.ssh is not None:
        texto = _ssh(c, e, "logs de la API en la EC2", c.ssh.cmd_logs_api())
        return None if texto is None else fiabilidad.registros_peticion(texto, {request_id})
    s.omitir(e, "leer el log de la API", f"{c.entorno.motivo}; contra la EC2 use --ssh usuario@host")
    return None


def hu_04(c: Contexto) -> None:
    s = c.salida
    s.titulo("HU-INV-04 · Validar un lote de activos en una sola llamada")
    s.nota("Como API de Telemetría requiero validar los activos de un lote de lecturas en una")
    s.nota("sola llamada, sin una petición HTTP por sensor, y descartar los que no existen.")
    if not c.entorno.disponible:
        s.nota(f"Sin el docker compose local se omite la evidencia en BD y logs ({c.entorno.motivo}).")
    # Fuera de local, los criterios 1 a 6 van como equipo-1 para no mezclarse con las llamadas
    # reales de Telemetría (equipo-2) que sirven de evidencia de integración (T-INV-11). El
    # criterio 7 sí necesita equipo-2: su línea se reconoce por el requestId de la corrida.
    quien: EquipoFalso = c.telemetria if c.entorno.disponible else EquipoFalso("Inventario", "equipo-1", c.api, s)  # fmt: skip
    s.nota(f"Los criterios 1 a 6 se envían como {quien.etiqueta}.")

    if c.toca(1):
        e = "HU-04 · Criterio 1"
        s.criterio(1, "Dado un lote de 1 a 200 ids únicos que existen, cuando Telemetría envía POST "
                   "/activos/consulta, entonces responde 200 con encontrados en el mismo orden de ids "
                   "y desconocidos: [].")  # fmt: skip
        ids = ["PL-002-TB-01", "PL-001-PS-07", "PL-003-PS-01", "PL-001-BB-01"]
        r, ok = _pedir_lote(c, quien, {"ids": ids}, 200, "Cuatro activos de la semilla, en un orden que no es el alfabético.")  # fmt: skip
        s.comprobar(e, f"encontrados = {_encontrados(r)} (mismo orden que ids)", ok and _encontrados(r) == ids)  # fmt: skip
        s.comprobar(e, f"desconocidos = {_desconocidos(r)} (se esperaba [])", ok and _cuerpo(r).get("desconocidos") == [])  # fmt: skip
        completos = all(set(a) >= {"id", "plantaId", "tipo", "estado", "capacidadNominalKw", "actualizadoEn"} for a in _cuerpo(r).get("encontrados") or [{}])  # fmt: skip
        s.comprobar(e, "cada activo viene completo (id, plantaId, tipo, estado, capacidadNominalKw, actualizadoEn)", ok and completos)  # fmt: skip
        r, ok = _pedir_lote(c, quien, {"ids": ["PL-001-PS-07"]}, 200, "El mínimo: un solo id.")
        s.comprobar(e, "un lote de 1 id → 200 con ese activo", ok and _encontrados(r) == ["PL-001-PS-07"])
        c.evidencia_sql(e, "los activos del lote", "select count(*) from activos where id = any(array['PL-002-TB-01','PL-001-PS-07','PL-003-PS-01','PL-001-BB-01'])", "4")  # fmt: skip
        s.pausa()

    if c.toca(2):
        e = "HU-04 · Criterio 2"
        s.criterio(2, "Dado un lote mixto, cuando se consulta, entonces responde 200: los existentes van "
                   "en encontrados y los inexistentes en desconocidos, ambos en el orden pedido; un id "
                   "desconocido no produce error.")  # fmt: skip
        ids = ["PL-999-PS-01", "PL-001-PS-07", "PL-998-TB-09", "PL-002-TB-01", "PL-001-PS-99"]
        r, ok = _pedir_lote(c, quien, {"ids": ids}, 200, "Lecturas de activos reales mezcladas con activos que no existen.")  # fmt: skip
        s.comprobar(e, f"encontrados = {_encontrados(r)}", ok and _encontrados(r) == ["PL-001-PS-07", "PL-002-TB-01"])  # fmt: skip
        s.comprobar(e, f"desconocidos = {_desconocidos(r)}", ok and _desconocidos(r) == ["PL-999-PS-01", "PL-998-TB-09", "PL-001-PS-99"])  # fmt: skip
        r, ok = _pedir_lote(c, quien, {"ids": ["PL-999-PS-01", "PL-999-PS-02"]}, 200, "Ninguno existe: sigue siendo 200.")  # fmt: skip
        s.comprobar(e, "todos desconocidos → 200 con encontrados: [] y los dos en desconocidos", ok and _cuerpo(r).get("encontrados") == [] and _desconocidos(r) == ["PL-999-PS-01", "PL-999-PS-02"])  # fmt: skip
        c.evidencia_sql(e, "los ids del lote que existen", "select string_agg(id, ',' order by id) from activos where id = any(array['PL-999-PS-01','PL-001-PS-07','PL-998-TB-09','PL-002-TB-01','PL-001-PS-99'])", "PL-001-PS-07,PL-002-TB-01")  # fmt: skip
        s.pausa()

    if c.toca(3):
        e = "HU-04 · Criterio 3"
        s.criterio(3, "Dado un lote vacío o con más de 200 ids, cuando se envía, entonces responde 400 "
                   "LOTE_FUERA_DE_RANGO.")  # fmt: skip
        for ids, que in (([], "lote vacío"), ([f"HU04-{i:03d}" for i in range(MAX_IDS_CONSULTA + 1)], "201 ids")):  # fmt: skip
            r, _ = _pedir_lote(c, quien, {"ids": ids}, 400, f"Rechazado: {que}.")
            _comprobar_error(c, e, r, "LOTE_FUERA_DE_RANGO", que)
        s.pausa()

    if c.toca(4):
        e = "HU-04 · Criterio 4"
        s.criterio(4, "Dado un lote con ids repetidos, cuando se envía, entonces responde 400 "
                   "IDS_REPETIDOS con detalles que indican cuáles se repiten.")  # fmt: skip
        ids = ["PL-001-PS-07", "PL-002-TB-01", "PL-001-PS-07", "PL-003-PS-01", "PL-002-TB-01"]
        r, _ = _pedir_lote(c, quien, {"ids": ids}, 400, "Dos ids aparecen dos veces.")
        _comprobar_error(c, e, r, "IDS_REPETIDOS", "ids repetidos")
        detalles = _cuerpo(r).get("detalles") or []
        textos = [f"{d.get('campo')}: {d.get('problema')}" for d in detalles if isinstance(d, dict)]
        s.evidencia("detalles", textos or ["(sin detalles)"])
        s.comprobar(e, "detalles señala ids[2] (PL-001-PS-07) e ids[4] (PL-002-TB-01)", [d.get("campo") for d in detalles if isinstance(d, dict)] == ["ids[2]", "ids[4]"] and "PL-001-PS-07" in textos[0] and "PL-002-TB-01" in textos[1])  # fmt: skip
        s.pausa()

    if c.toca(5):
        e = "HU-04 · Criterio 5"
        s.criterio(5, "Dado un cuerpo inválido (sin ids, ids que no es arreglo, un id fuera del patrón "
                   "^[A-Za-z0-9_-]{1,64}$ o campos extra), cuando se envía, entonces responde 400 "
                   "SOLICITUD_INVALIDA.")  # fmt: skip
        casos: list[tuple[Any, str]] = [
            ({}, "sin ids"),
            ({"ids": "PL-001-PS-07"}, "ids no es un arreglo"),
            ({"ids": ["PL-001-PS-07", "PL 001"]}, "id con un espacio"),
            ({"ids": ["x" * 65]}, "id de 65 caracteres"),
            ({"ids": ["PL-001-PS-07"], "extra": True}, "campo extra"),
        ]
        for cuerpo, que in casos:
            r, _ = _pedir_lote(c, quien, cuerpo, 400, f"Rechazado: {que}.")
            _comprobar_error(c, e, r, "SOLICITUD_INVALIDA", que)
        s.pausa()

    if c.toca(6):
        e = "HU-04 · Criterio 6"
        s.criterio(6, "Dado un lote de 200 ids, cuando se consulta, entonces Inventario hace una sola "
                   "consulta a PostgreSQL (WHERE id = ANY($1)), no una por id, y responde en menos de "
                   "1 s en local.")  # fmt: skip
        ids = _ids_existentes(c, MAX_IDS_CONSULTA)
        if len(ids) != MAX_IDS_CONSULTA:
            s.comprobar(e, f"se obtuvieron {len(ids)} ids del catálogo (se necesitan 200)", False)
        else:
            if c.entorno.disponible:
                r = _contar_consultas(c, quien, e, ids)
            else:
                s.omitir(e, "contar las consultas en el log de PostgreSQL", c.entorno.motivo)
                r, _ = _pedir_lote(c, quien, {"ids": ids}, 200, f"Lote de {len(ids)} ids que existen.")
            if r is not None:
                s.comprobar(e, "los 200 vuelven en encontrados, en el orden pedido", r.estado == 200 and _encontrados(r) == ids)  # fmt: skip
                s.comprobar(e, f"respondió en {r.ms:.0f} ms (menos de 1000 ms)", r.estado == 200 and r.ms < 1000)  # fmt: skip
        s.pausa()

    if c.toca(7):
        e = "HU-04 · Criterio 7"
        s.criterio(7, "Dado que la petición trae X-Equipo-Consumidor: equipo-2, cuando se procesa, "
                   "entonces el log de Inventario registra la llamada con ese equipo y el requestId "
                   "devuelto.")  # fmt: skip
        id_ = str(uuid4())
        _curl_lote(c, c.telemetria, {"ids": ["PL-001-PS-07"]})
        c.salida.comando(f'  -H "X-Request-Id: {id_}"', "con su propio identificador")
        r = c.api.enviar("POST", RUTA_CONSULTA, c.telemetria.codigo, {"ids": ["PL-001-PS-07"]}, request_id=id_)  # fmt: skip
        s.respuesta(r, 200, f"Telemetría envía su propio X-Request-Id: {id_}")
        devuelto = r.cabeceras.get("x-request-id", "")
        s.comprobar(e, f"la respuesta devuelve X-Request-Id {devuelto}", r.estado == 200 and devuelto == id_)  # fmt: skip
        registros = _registro_api(c, e, id_)
        if registros is not None:
            s.evidencia("Línea de log de esta petición", [json.dumps(x, ensure_ascii=False) for x in registros] or ["(no apareció)"])  # fmt: skip
            s.comprobar(e, "una línea JSON con POST /activos/consulta, estado 200, equipo equipo-2 y ese requestId", (
                len(registros) == 1 and registros[0].get("metodo") == "POST"
                and registros[0].get("ruta") == RUTA_CONSULTA and registros[0].get("estado") == 200
                and registros[0].get("equipo") == "equipo-2" and registros[0].get("requestId") == id_
            ))  # fmt: skip
        s.pausa()


def hu_05(c: Contexto) -> None:
    s = c.salida
    s.titulo("HU-INV-05 · Reportar cambios de estado en lote")
    if not c.entorno.disponible:
        s.comprobar("HU-INV-05", f"Se requiere PostgreSQL local: {c.entorno.motivo}", False)
        return

    try:
        with estados.activos_de_prueba(c.entorno, [
            "operativo", "operativo", "operativo", "operativo", "fuera_de_servicio",
        ]) as (planta, ids):
            _verificar_hu_05(c, planta, ids)
    except (KeyError, RuntimeError) as error:
        s.comprobar("HU-INV-05", f"Evidencia en PostgreSQL: {error}", False)


def _verificar_hu_05(c: Contexto, planta: str, ids: list[str]) -> None:
    s = c.salida
    inicial, posterior = estados.INICIAL, estados.POSTERIOR
    actualizar, igual, viejo, conflicto, invalido, desconocido = ids
    cambios = [
        estados.cambio(viejo, "fuera_de_servicio", estados.ANTERIOR),
        estados.cambio(desconocido, "en_mantenimiento", posterior),
        estados.cambio(actualizar, "fuera_de_servicio", posterior),
        estados.cambio(invalido, "operativo", posterior),
        estados.cambio(igual, "operativo", "2026-11-29T09:00:00-05:00"),
        estados.cambio(conflicto, "en_mantenimiento", inicial, origen="mantenimiento"),
    ]
    esperados = [
        "anterior", "desconocido", "actualizado", "transicion_invalida", "sin_cambios", "conflicto",
    ]
    antes = estados.evidencia_bd(c.entorno, s, planta, "Antes del lote")
    if c.toca(1):
        s.criterio(1, "Un lote válido responde 200 con resultados en el mismo orden, resumen, duración y workers.")
    r = c.telemetria.actualizar_estados(cambios)
    s.respuesta(r, 200, "Un lote mixto ejercita los seis resultados posibles.")
    despues = estados.evidencia_bd(c.entorno, s, planta, "Después del lote")
    por_id = {item.get("id"): item for item in estados.resultados(r)}

    def coincide(id_: str, resultado: str, estado: str, fecha: str) -> bool:
        item = por_id.get(id_, {})
        return (
            r.estado == 200 and item.get("resultado") == resultado
            and estados.estado_coincide(item, estado, fecha)
            and despues[id_][:2] == (estado, fecha)
        )

    def verificar(numero: int, texto: str, correcto: bool) -> None:
        if c.toca(numero):
            if numero != 1:
                s.criterio(numero, texto)
            s.comprobar(f"HU-05 · Criterio {numero}", texto, correcto)
            s.pausa()

    verificar(1, "200, orden, conteos, duracionMs y workers", estados.lote_coincide(r, cambios, esperados))
    verificar(2, "La transición permitida queda vigente con la marca nueva", (
        coincide(actualizar, "actualizado", "fuera_de_servicio", posterior)
        and antes[actualizar][2] != despues[actualizar][2]
    ))
    verificar(3, "El mismo instante y estado da sin_cambios sin escritura", (
        coincide(igual, "sin_cambios", "operativo", inicial) and antes[igual] == despues[igual]
    ))
    verificar(4, "Una marca anterior devuelve el estado y la marca vigentes", (
        coincide(viejo, "anterior", "operativo", inicial) and antes[viejo] == despues[viejo]
    ))
    verificar(5, "El mismo instante con otro estado da conflicto", (
        coincide(conflicto, "conflicto", "operativo", inicial) and antes[conflicto] == despues[conflicto]
    ))
    verificar(6, "Fuera de servicio a operativo da transicion_invalida", (
        coincide(invalido, "transicion_invalida", "fuera_de_servicio", inicial)
        and antes[invalido] == despues[invalido]
    ))
    verificar(7, "El desconocido omite estado y marca y el lote sigue", (
        por_id.get(desconocido) == {"id": desconocido, "resultado": "desconocido"}
        and len(por_id) == len(cambios) and por_id.get(actualizar, {}).get("resultado") == "actualizado"
        and desconocido not in despues
    ))

    if c.toca(8):
        s.criterio(8, "El reenvío es idempotente y un evento atrasado no pisa el estado vigente.")
        reenvio = c.telemetria.actualizar_estados(cambios)
        s.respuesta(reenvio, 200, "Se reenvían las marcas originales.")
        repetidos = ["sin_cambios" if resultado == "actualizado" else resultado for resultado in esperados]
        final = estados.evidencia_bd(c.entorno, s, planta, "Después del reenvío")
        s.comprobar("HU-05 · Criterio 8", "Reenvío idempotente sin escrituras", (
            estados.lote_coincide(reenvio, cambios, repetidos) and final == despues
        ))
        atrasado = [estados.cambio(actualizar, "en_mantenimiento", inicial)]
        tardio = c.telemetria.actualizar_estados(atrasado)
        s.respuesta(tardio, 200, "Llega un evento anterior para el activo que cambió.")
        final = estados.evidencia_bd(c.entorno, s, planta, "Después del evento atrasado")
        items = estados.resultados(tardio)
        s.comprobar("HU-05 · Criterio 8", "El evento válido más reciente sigue vigente", (
            estados.lote_coincide(tardio, atrasado, ["anterior"])
            and estados.estado_coincide(items[0], "fuera_de_servicio", posterior)
            and final == despues
        ))
        s.pausa()

    if c.toca(9):
        s.criterio(9, "Un lote inválido responde 400 con su código y no escribe nada.")
        valido = estados.cambio(actualizar, "en_mantenimiento", "2026-11-29T14:02:00Z")
        otro = estados.cambio(igual, "en_mantenimiento", posterior)
        casos = [
            ("vacío", [], "LOTE_FUERA_DE_RANGO"),
            ("101 cambios", [valido] + [
                {**otro, "id": f"{planta}-X-{i}"} for i in range(100)
            ], "LOTE_FUERA_DE_RANGO"),
            ("id repetido", [valido, valido], "IDS_REPETIDOS"),
            ("fecha sin zona", [valido, {**otro, "actualizadoEn": posterior[:-1]}], "SOLICITUD_INVALIDA"),
            ("estado inválido", [valido, {**otro, "estado": "roto"}], "SOLICITUD_INVALIDA"),
            ("origen inválido", [valido, {**otro, "origen": "sensor"}], "SOLICITUD_INVALIDA"),
            ("campo extra", [valido, {**otro, "extra": True}], "SOLICITUD_INVALIDA"),
        ]
        correcto = True
        for nombre, elementos, codigo in casos:
            r = c.telemetria.actualizar_estados(elementos)
            http_ok = s.respuesta(r, 400, nombre)
            guardado = estados.evidencia_bd(c.entorno, s, planta, f"Después de rechazar {nombre}")
            correcto &= http_ok and estados.cuerpo(r).get("codigo") == codigo and guardado == despues
        s.comprobar("HU-05 · Criterio 9", "Todos los lotes inválidos se rechazan sin escrituras", correcto)
        s.pausa()


def hu_07(c: Contexto) -> None:
    s = c.salida
    s.titulo("HU-INV-07 · Respuestas predecibles ante sobrecarga y fallas")
    if c.toca(1):
        s.criterio(1, "PostgreSQL responde y /health describe el estado de la API.")
        r = c.api.enviar("GET", "/health")
        s.respuesta(r, 200, "Consulta con PostgreSQL disponible.")
        s.comprobar("HU-07 · Criterio 1", "disponible, ok, versión y tiempo activo", fiabilidad.salud_valida(r, True))
        s.pausa()

    if c.toca(2) or c.toca(7):
        _caida_y_recuperacion_hu_07(c)

    if c.toca(3):
        s.criterio(3, "Una ráfaga concurrente llena la admisión y /health sigue disponible.")
        if c.entorno.disponible:
            fiabilidad.verificar_rafaga(c.api, s)
        else:
            s.omitir("HU-07 · Criterio 3", "ráfaga de admisión", c.entorno.motivo)
        s.pausa()

    if c.toca(4):
        s.criterio(4, "Los errores siguen el esquema Error en JSON.")
        for ruta, status, codigo in (
            ("/activos?limit=0", 400, "SOLICITUD_INVALIDA"),
            ("/no-existe-hu07", 404, "NO_ENCONTRADO"),
        ):
            r = c.api.enviar("GET", ruta, "equipo-4")
            s.respuesta(r, status, f"GET {ruta}")
            s.comprobar("HU-07 · Criterio 4", f"HTTP {status} {codigo}", fiabilidad.error_valido(r, status, codigo))
        s.nota("Las pruebas del manejador verifican los sobres 409, 422 y 500.")
        s.pausa()

    if c.toca(5):
        s.criterio(5, "Se devuelve el UUID del consumidor o uno generado por Inventario.")
        id_ = str(uuid4())
        for enviado in (id_, "", "id-invalido"):
            r = c.api.enviar("GET", "/health", request_id=enviado or None)
            recibido = r.cabeceras.get("x-request-id", "")
            esperado = recibido == enviado if enviado == id_ else fiabilidad.identificador_valido(recibido)
            s.evidencia("X-Request-Id", [f"enviado: {enviado or '(ausente)'} | recibido: {recibido}"])
            s.comprobar("HU-07 · Criterio 5", "HTTP 200 con el identificador esperado", r.estado == 200 and esperado)
        s.pausa()

    if c.toca(6):
        _logs_hu_07(c)


def _caida_y_recuperacion_hu_07(c: Contexto) -> None:
    s = c.salida
    if not c.parar_bd or not c.entorno.disponible:
        motivo = "se pidió --sin-parar-bd" if not c.parar_bd else c.entorno.motivo
        for numero in (2, 7):
            if c.toca(numero):
                s.omitir(f"HU-07 · Criterio {numero}", "detener e iniciar PostgreSQL", motivo)
        return

    try:
        identidad = c.entorno.identidad_api() if c.toca(7) else ""
        s.comando(c.entorno.texto("stop", "db"), "Detener PostgreSQL")
        try:
            detenida = c.entorno.parar_bd()
            if not detenida:
                s.comprobar("HU-07", "se pudo detener PostgreSQL", False)
            elif c.toca(2):
                s.criterio(2, "Con PostgreSQL detenido, /health y las operaciones responden 503.")
                r = c.api.enviar("GET", "/health")
                s.respuesta(r, 503, "GET /health con PostgreSQL detenido.")
                s.comprobar("HU-07 · Criterio 2", "503 no_disponible/error", fiabilidad.salud_valida(r, False))
                for metodo, ruta, cuerpo in (
                    ("GET", "/activos?limit=1", None),
                    ("POST", estados.RUTA, {"cambios": [
                        estados.cambio(f"HU07-{uuid4().hex}", "en_mantenimiento", estados.POSTERIOR),
                    ]}),
                ):
                    r = c.api.enviar(metodo, ruta, "equipo-2", cuerpo)
                    s.respuesta(r, 503, f"{metodo} {ruta} con PostgreSQL detenido.")
                    s.comprobar("HU-07 · Criterio 2", "503 NO_DISPONIBLE con esquema Error", (
                        fiabilidad.error_valido(r, 503, "NO_DISPONIBLE")
                    ))
        finally:
            s.comando(c.entorno.texto("start", "db"), "Restaurar PostgreSQL")
            iniciada = c.entorno.iniciar_bd()
            s.comprobar("HU-07", "PostgreSQL inició", iniciada)

        if c.toca(7) and detenida:
            s.criterio(7, "PostgreSQL vuelve y la API se recupera sin reiniciarse.")
            recuperada = iniciada and _esperar_salud(c)
            s.comprobar("HU-07 · Criterio 7", "/health volvió a 200", recuperada)
            final = c.entorno.identidad_api()
            s.evidencia("Contenedor y hora de arranque de la API", [f"Antes: {identidad}", f"Después: {final}"])
            s.comprobar("HU-07 · Criterio 7", "La API conserva su contenedor y hora de arranque", identidad == final)
    except (OSError, RuntimeError, TimeoutExpired) as error:
        s.comprobar("HU-07", f"No se pudo completar la prueba con Docker: {error}", False)
    s.pausa()


def _logs_hu_07(c: Contexto) -> None:
    s = c.salida
    escena = "HU-07 · Criterio 6"
    s.criterio(6, "Cada petición tiene un registro JSON con su equipo e identificador.")
    if not c.entorno.disponible:
        s.omitir(escena, "leer los logs de la API", c.entorno.motivo)
        return
    esperados = {}
    for cabecera, equipo in (("equipo-4", "equipo-4"), ("equipo-9", "desconocido"), (None, "desconocido")):
        id_ = str(uuid4())
        r = c.api.enviar("GET", "/health", cabecera, request_id=id_)
        s.comprobar(escena, f"X-Equipo-Consumidor {cabecera or '(ausente)'} → HTTP 200", (
            r.estado == 200 and r.cabeceras.get("x-request-id") == id_
        ))
        esperados[id_] = equipo
    s.comando(c.entorno.texto("logs", "--no-color", "--tail", "2000", "api"), "Registros de la API")
    try:
        registros = fiabilidad.registros_peticion(c.entorno.registros(), set(esperados))
    except (OSError, TimeoutExpired) as error:
        s.comprobar(escena, f"No se pudieron leer los logs de la API: {error}", False)
        return
    s.evidencia("Registros de los equipos de esta corrida", [json.dumps(r, ensure_ascii=False) for r in registros])
    s.comprobar(escena, "Una línea JSON por requestId, con los campos y equipos esperados", (
        len(registros) == len(esperados) and {r["requestId"] for r in registros} == esperados.keys()
        and all(
            r.get("ruta") == "/health" and r.get("metodo") == "GET" and r.get("estado") == 200
            and type(r.get("duracionMs")) in (int, float) and r["duracionMs"] >= 0
            and r.get("equipo") == esperados[r["requestId"]]
            for r in registros
        )
    ))
    s.pausa()


# ---------------------------------------------------------------------------------------------
# HU-INV-08 · Inventario desplegado en EC2 y en Floci
# ---------------------------------------------------------------------------------------------
MIB = 1024 * 1024
LIMITE_MEMORIA_MIB = {"api": 128, "db": 256}  # mem_limit de docker-compose.yaml
ACTIVO_SEMILLA = "PL-001-PS-07"
# Ida y vuelta válida desde cualquier estado (domain.PuedeTransicionar): así la prueba entre
# réplicas deja el activo como estaba y no altera los conteos de las demás demos.
IDA = {"operativo": "en_mantenimiento", "en_mantenimiento": "operativo", "fuera_de_servicio": "en_mantenimiento"}  # fmt: skip


def _marca_utc(desfase_s: int = 0) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + desfase_s))


def _misma_marca(a: Any, b: str) -> bool:
    try:
        return datetime.fromisoformat(str(a)) == datetime.fromisoformat(b)
    except ValueError:
        return False


def _ssh(c: Contexto, e: str, que: str, comando: str) -> str | None:
    """Corre un comando de solo lectura en la EC2; None (y omitido o ✗) si no se puede."""
    if c.ssh is None:
        c.salida.omitir(e, que, "sin --ssh usuario@host no se entra a la EC2")
        return None
    c.salida.comando(c.ssh.texto(comando), "Por SSH en la EC2")
    try:
        r = c.ssh.correr(comando)
    except (OSError, subprocess.TimeoutExpired) as error:
        c.salida.comprobar(e, f"{que}: ssh no respondió ({error})", False)
        return None
    if r.returncode != 0:
        detalle = (r.stderr.strip().splitlines() or ["sin detalle"])[-1][:160]
        c.salida.comprobar(e, f"{que}: el comando falló ({detalle})", False)
        return None
    return r.stdout


def _floci(c: Contexto, e: str, que: str) -> infra.Kubectl | None:
    if c.kubectl is None:
        c.salida.omitir(e, que, "sin --floci (antes: source infra/floci/entorno.sh)")
        return None
    motivo = c.kubectl.disponible()
    if motivo:
        c.salida.omitir(e, que, motivo)
        return None
    return c.kubectl


def hu_08(c: Contexto) -> None:
    s = c.salida
    s.titulo("HU-INV-08 · Inventario desplegado en EC2 y en Floci")
    s.nota("Como equipo consumidor requiero acceder a Inventario en EC2 y en Floci para integrar mi")
    s.nota("servicio contra la versión real, en una URL publicada que no cambie sin aviso.")
    url = urlsplit(c.config.url)
    host, puerto = url.hostname or "", url.port or (443 if url.scheme == "https" else 80)
    local = host in ("localhost", "127.0.0.1", "::1")
    # equipo-1: nuestras propias pruebas no se confunden con el consumo de otros equipos (T-INV-11).
    yo = EquipoFalso("Inventario", "equipo-1", c.api, s)
    s.nota(f"Todas las peticiones van con X-Equipo-Consumidor: {yo.codigo}.")
    if local:
        s.nota("La URL es local: los criterios de la EC2 (1 a 4) no prueban el despliegue real.")

    if c.toca(1):
        e = "HU-08 · Criterio 1"
        s.criterio(1, "Dado Inventario en EC2 (1 GiB), cuando un cliente fuera de AWS consulta "
                   "/health, entonces recibe 200 disponible/ok, y GET /activos/PL-001-PS-07 devuelve "
                   "el activo semilla.")  # fmt: skip
        s.nota(f"Cliente: esta máquina → {c.config.url}")
        r, ok = c.http(yo, "GET", "/health", 200, "Salud del servicio y de su base de datos.")
        cuerpo = _cuerpo(r)
        s.comprobar(e, f"/health → estado {cuerpo.get('estado')}, baseDatos {cuerpo.get('baseDatos')}, versión {str(cuerpo.get('version', ''))[:7]}", ok and cuerpo.get("estado") == "disponible" and cuerpo.get("baseDatos") == "ok")  # fmt: skip
        r, ok = c.http(yo, "GET", f"/activos/{ACTIVO_SEMILLA}", 200, "El activo semilla del catálogo.")  # fmt: skip
        s.comprobar(e, f"GET /activos/{ACTIVO_SEMILLA} → id {_cuerpo(r).get('id')}, plantaId {_cuerpo(r).get('plantaId')}", ok and _cuerpo(r).get("id") == ACTIVO_SEMILLA and _cuerpo(r).get("plantaId") == "PL-001")  # fmt: skip
        s.pausa()

    if c.toca(2):
        e = "HU-08 · Criterio 2"
        s.criterio(2, "Dado el despliegue en EC2, cuando se revisa la instancia, entonces solo se "
                   "publica el puerto de la API (más el 22 del CD, solo con llave), PostgreSQL no es "
                   "accesible desde fuera, la swap está activa y los límites son API ≤ 128 MiB y "
                   "PostgreSQL ≤ 256 MiB.")  # fmt: skip
        if local:
            s.omitir(e, "puertos vistos desde fuera", "la URL es local, no la EC2")
        else:
            s.comando(f"python -c \"import socket; socket.create_connection(('{host}', 5432), 3)\"", "Desde esta máquina (debe fallar)")  # fmt: skip
            s.comprobar(e, f"{host}:{puerto} (API) acepta conexiones", infra.puerto_abierto(host, puerto))  # fmt: skip
            s.comprobar(e, f"{host}:5432 (PostgreSQL) NO acepta conexiones desde fuera", not infra.puerto_abierto(host, 5432))  # fmt: skip
            s.nota(f"El 22 {'está abierto' if infra.puerto_abierto(host, 22) else 'está cerrado'}: "
                   "es el SSH del CD y solo entra con la llave (ver infra/README.md, sección 3).")  # fmt: skip
        if c.ssh is not None:
            memoria = _ssh(c, e, "swap y memoria", c.ssh.cmd_memoria)
            if memoria is not None:
                swap, _, libre = memoria.partition("---")
                s.evidencia("swapon --show · free -m", [*swap.strip().splitlines(), *libre.strip().splitlines()])  # fmt: skip
                s.comprobar(e, "la swap está activa", bool(swap.strip()))
            salida = _ssh(c, e, "límites de memoria de los contenedores", c.ssh.cmd_contenedores)
            if salida is not None:
                contenedores, uso = infra.leer_contenedores(salida)
                s.evidencia("docker inspect (límite y reinicio) · docker stats --no-stream (uso)", [
                    f"{x.nombre}: límite {x.memoria_bytes // MIB} MiB, restart {x.reinicio}, uso {uso.get(x.nombre, '?')}"
                    for x in contenedores
                ])  # fmt: skip
                por_servicio = {infra.servicio_de(x.nombre): x for x in contenedores}
                for servicio, limite in LIMITE_MEMORIA_MIB.items():
                    x = por_servicio.get(servicio)
                    mib = x.memoria_bytes // MIB if x else 0
                    s.comprobar(e, f"{servicio}: límite {mib} MiB (≤ {limite} MiB) y restart {x.reinicio if x else '?'}", x is not None and 0 < mib <= limite and x.reinicio == "unless-stopped")  # fmt: skip
            puertos = _ssh(c, e, "puertos que escucha el host", c.ssh.cmd_puertos)
            if puertos is not None:
                locales = [campos[3] for campos in map(str.split, puertos.splitlines()) if len(campos) > 3]
                s.evidencia("ss -tlnH (dirección local de cada puerto en escucha)", locales)
                s.comprobar(e, "el host no escucha en el 5432 (PostgreSQL solo en la red del compose)", not any(d.endswith(":5432") for d in locales))  # fmt: skip
        else:
            s.omitir(e, "swap, límites de memoria y puertos del host", "sin --ssh usuario@host no se entra a la EC2")  # fmt: skip
        s.pausa()

    if c.toca(3):
        e = "HU-08 · Criterio 3"
        s.criterio(3, "Dado que se reinicia la instancia o los contenedores, cuando vuelven, entonces "
                   "el catálogo se conserva (volumen con nombre) y la semilla no se vuelve a cargar.")  # fmt: skip
        r, ok = c.http(yo, "GET", "/activos?limit=1", 200, "El catálogo sigue completo.")
        s.comprobar(e, f"total de activos {_cuerpo(r).get('total')} (se esperaba {TOTAL_ACTIVOS}: la semilla no se duplicó)", ok and _cuerpo(r).get("total") == TOTAL_ACTIVOS)  # fmt: skip
        if c.ssh is not None:
            volumen = _ssh(c, e, "volumen de PostgreSQL", c.ssh.cmd_volumen())
            contenedores_txt = _ssh(c, e, "inicio de los contenedores", c.ssh.cmd_contenedores) if volumen is not None else None  # fmt: skip
            if volumen is not None and contenedores_txt is not None:
                nombre, _, creado_txt = volumen.strip().partition("|")
                creado = infra.fecha_docker(creado_txt)
                api = next((x for x in infra.leer_contenedores(contenedores_txt)[0] if infra.servicio_de(x.nombre) == "api"), None)  # fmt: skip
                s.evidencia("Volumen y último arranque de la API", [
                    f"{nombre} creado {creado_txt.strip()}",
                    f"api iniciado {api.iniciado.isoformat() if api and api.iniciado else '?'}",
                ])  # fmt: skip
                s.comprobar(e, "el volumen es anterior al último arranque de la API: los datos sobrevivieron al redespliegue", bool(creado and api and api.iniciado and creado < api.iniciado))  # fmt: skip
        else:
            s.omitir(e, "volumen con nombre anterior al último despliegue", "sin --ssh usuario@host no se entra a la EC2")  # fmt: skip
        s.pausa()

    if c.toca(4):
        e = "HU-08 · Criterio 4"
        s.criterio(4, "Dado que la URL de EC2 cambia, cuando se despliega, entonces la fila de "
                   "Inventario en el Directorio se actualiza el mismo día (URL base, contrato, "
                   "health, fecha).")  # fmt: skip
        # Sin c.http: el contrato completo no cabe en pantalla; se muestra solo su versión.
        c.curl("GET", "/openapi.yaml", yo.codigo)
        r = c.api.enviar("GET", "/openapi.yaml", yo.codigo)
        contrato = _cuerpo(r)
        s.comprobar(e, f"GET /openapi.yaml → {r.estado}, OpenAPI {contrato.get('openapi')}, «{(contrato.get('info') or {}).get('title')}» v{(contrato.get('info') or {}).get('version')}", r.estado == 200 and bool(contrato.get("openapi")))  # fmt: skip
        s.evidencia("Fila esperada en el Directorio", [
            f"URL base: {c.config.url}", f"Contrato: {c.config.url}/openapi.yaml",
            f"Health:   {c.config.url}/health", f"Fecha:    {time.strftime('%d/%m/%Y')}",
        ])  # fmt: skip
        s.omitir(e, "la fila del Directorio coincide con estas URL", "hoja externa: se revisa a mano")
        s.pausa()

    if c.toca(5):
        e = "HU-08 · Criterio 5"
        s.criterio(5, "Dado el clúster EKS emulado en Floci, cuando se aplican los manifiestos, "
                   "entonces hay 2/2 réplicas Ready detrás de un Service, la configuración llega por "
                   "ConfigMap y las credenciales por Secret.")  # fmt: skip
        k = _floci(c, e, "2 réplicas Ready, Service, ConfigMap y Secret")
        if k is not None:
            try:
                s.comando(k.texto("get", "deploy,pods,svc,endpointslices,configmap,secret"), "Comando")
                deploy = k.json("get", "deployment", "inventario")
                pods, endpoints = k.pods_listos(), k.endpoints_listos()
                replicas, listas = deploy["spec"].get("replicas"), deploy.get("status", {}).get("readyReplicas", 0)  # fmt: skip
                s.evidencia("Pods de la API Ready", pods)
                s.comprobar(e, f"Deployment inventario: {listas}/{replicas} réplicas Ready (se esperaban 2/2)", replicas == listas == 2)  # fmt: skip
                s.comprobar(e, f"Service inventario con {endpoints} endpoints listos (se esperaban 2)", endpoints == 2)  # fmt: skip
                api = next(x for x in deploy["spec"]["template"]["spec"]["containers"] if x["name"] == "api")
                env_from = api.get("envFrom", [])
                s.evidencia("envFrom del contenedor api", [json.dumps(x) for x in env_from])
                s.comprobar(e, "la configuración llega por el ConfigMap inventario-config", any((x.get("configMapRef") or {}).get("name") == "inventario-config" for x in env_from))  # fmt: skip
                s.comprobar(e, "la contraseña llega por el Secret inventario-db", any((x.get("secretRef") or {}).get("name") == "inventario-db" for x in env_from))  # fmt: skip
                existen = k.correr("get", "configmap/inventario-config", "secret/inventario-db", "-o", "name")
                s.comprobar(e, "el ConfigMap y el Secret existen en el namespace", existen.returncode == 0 and len(existen.stdout.split()) == 2)  # fmt: skip
            except (RuntimeError, KeyError, StopIteration, ValueError) as error:
                s.comprobar(e, f"consultar el clúster: {error}", False)
        s.pausa()

    if c.toca(6):
        e = "HU-08 · Criterio 6"
        s.criterio(6, "Dado Floci, cuando se escribe un activo por una réplica y se lee por la otra, "
                   "entonces el dato es el mismo, y al borrar un pod el Service sigue respondiendo y "
                   "el pod se recrea.")  # fmt: skip
        k = _floci(c, e, "escritura entre réplicas y borrado de un pod")
        if k is not None:
            try:
                _entre_replicas(c, e, k)
                if c.borrar_pod:
                    _borrar_pod(c, e, k)
                else:
                    s.omitir(e, "borrar un pod con el Service respondiendo", "se pidió --sin-borrar-pod")
            except (RuntimeError, KeyError, ValueError, httpx.HTTPError) as error:
                s.comprobar(e, f"prueba en Floci: {error}", False)
        s.pausa()

    if c.toca(7):
        e = "HU-08 · Criterio 7"
        s.criterio(7, "Dado un tercero con los prerrequisitos documentados, cuando sigue el README de "
                   "infra/, entonces recrea EC2 y Floci solo desde IaC, sin pasos manuales y sin "
                   "secretos en el repositorio.")  # fmt: skip
        raiz = Path.cwd()
        guia = raiz / "infra" / "README.md"
        s.comprobar(e, "existe infra/README.md", guia.is_file())
        texto = guia.read_text(encoding="utf-8") if guia.is_file() else ""
        s.comprobar(e, "el README trae la recreación en limpio: Floci con recrear.sh y EC2 con desplegar.sh --sin-cd",
                    "Recreación en limpio" in texto and "recrear.sh" in texto and "--sin-cd" in texto)  # fmt: skip
        scripts = ["infra/floci/recrear.sh", "infra/ec2/desplegar.sh"]
        faltan = [a for a in scripts if not os.access(raiz / a, os.X_OK)]
        s.comprobar(e, "scripts de recreación ejecutables: " + ", ".join(scripts) + (f" (faltan: {', '.join(faltan)})" if faltan else ""), not faltan)  # fmt: skip
        s.comando("git ls-files | grep -E '(^|/)\\.env$|credenciales$|kubeconfig$|\\.tfstate|\\.pem$'", "Secretos versionados (debe salir vacío)")  # fmt: skip
        secretos = infra.archivos_secretos_en_git(raiz)
        if secretos is None:
            s.omitir(e, "ningún secreto versionado", "no se pudo consultar git desde esta carpeta")
        else:
            s.comprobar(e, "ningún secreto versionado" + (f" (encontrados: {', '.join(secretos)})" if secretos else ""), not secretos)  # fmt: skip
        s.omitir(e, "otra persona siguió el README de punta a punta", "se comprueba a mano")
        s.pausa()


def _entre_replicas(c: Contexto, e: str, k: infra.Kubectl) -> None:
    """Escribe por la réplica A y lee por la B; luego al revés, dejando el activo como estaba."""
    s = c.salida
    pods = k.pods_listos()
    if len(pods) < 2:
        s.comprobar(e, f"hay 2 réplicas Ready para la prueba (hay {len(pods)})", False)
        return
    a, b = pods[:2]
    s.nota(f"Cada réplica por su propio port-forward (a un pod, no al Service): A = {a}, B = {b}.")
    s.comando(f"{k.texto('port-forward', f'pod/{a}', ':8080')}\n{k.texto('port-forward', f'pod/{b}', ':8080')}", "Comandos")  # fmt: skip
    cabeceras = {"X-Equipo-Consumidor": "equipo-1"}
    ruta = f"/activos/{ACTIVO_SEMILLA}"
    with k.port_forward(a) as url_a, k.port_forward(b) as url_b, \
            httpx.Client(base_url=url_a, timeout=10, headers=cabeceras) as pa, \
            httpx.Client(base_url=url_b, timeout=10, headers=cabeceras) as pb:  # fmt: skip
        inicial = pb.get(ruta).json()
        e0 = inicial.get("estado")
        if e0 not in IDA:
            s.comprobar(e, f"leer {ACTIVO_SEMILLA} por B (estado {e0!r})", False)
            return
        pasos = [("A", pa, "B", pb, IDA[e0], _marca_utc()), ("B", pb, "A", pa, e0, _marca_utc(1))]
        s.evidencia(f"Antes, leído por B ({b})", [f"{ACTIVO_SEMILLA}: {e0} desde {inicial.get('actualizadoEn')}"])  # fmt: skip
        for escribe, cliente_w, lee, cliente_r, estado, marca in pasos:
            cuerpo = {"cambios": [estados.cambio(ACTIVO_SEMILLA, estado, marca)]}
            s.solicitud(f"réplica {escribe}", "POST", estados.RUTA, cuerpo)
            w = cliente_w.post(estados.RUTA, json=cuerpo)
            if w.headers.get("x-inventario-demo"):
                s.comprobar(e, "la imagen de Floci trae la escritura real (HU-INV-05); hoy responde un ejemplo del contrato: redesplegar con la imagen de main", False)  # fmt: skip
                return
            resultado = (w.json().get("resultados") or [{}])[0] if w.status_code == 200 else {}
            s.comprobar(e, f"POST por {escribe} → {w.status_code} {resultado.get('resultado')} ({estado}, {marca})", w.status_code == 200 and resultado.get("resultado") == "actualizado")  # fmt: skip
            leido = cliente_r.get(ruta).json()
            s.evidencia(f"Leído por {lee}", [f"{ACTIVO_SEMILLA}: {leido.get('estado')} desde {leido.get('actualizadoEn')}"])  # fmt: skip
            s.comprobar(e, f"la réplica {lee} ve lo que escribió {escribe}: {leido.get('estado')}", leido.get("estado") == estado and _misma_marca(leido.get("actualizadoEn"), marca))  # fmt: skip
    s.nota(f"{ACTIVO_SEMILLA} vuelve a {e0}: las dos réplicas comparten el mismo PostgreSQL.")


def _borrar_pod(c: Contexto, e: str, k: infra.Kubectl, peticiones: int = 60) -> None:
    """Peticiones continuas por el Service mientras se borra un pod; luego espera al reemplazo."""
    s = c.salida
    antes = k.pods_listos()
    if not antes:
        s.comprobar(e, "hay un pod de la API para borrar", False)
        return
    victima = antes[0]
    s.evidencia("Pods antes", antes)
    s.nota(f"{peticiones} peticiones por el Service (kubectl proxy) mientras se borra {victima}.")
    s.comando(f"kubectl proxy --port=0\n{k.texto('delete', 'pod', victima, '--wait=false')}", "Comandos")
    codigos: list[int] = []
    with k.proxy() as url, httpx.Client(base_url=url, timeout=10, headers={"X-Equipo-Consumidor": "equipo-1"}) as cliente:  # fmt: skip
        for i in range(peticiones):
            if i == peticiones // 4:
                borrado = k.correr("delete", "pod", victima, "--wait=false")
                if borrado.returncode != 0:
                    raise RuntimeError(f"no se pudo borrar {victima}: {borrado.stderr.strip()[:160]}")
            try:
                codigos.append(cliente.get(f"/activos/{ACTIVO_SEMILLA}").status_code)
            except httpx.TransportError:
                codigos.append(0)
            c.dormir(0.1)
    conteo = {codigo: codigos.count(codigo) for codigo in sorted(set(codigos))}
    s.evidencia("Códigos HTTP durante el borrado", [", ".join(f"{n} × {cod or 'sin respuesta'}" for cod, n in conteo.items())])  # fmt: skip
    s.comprobar(e, f"el Service siguió respondiendo: {codigos.count(200)}/{peticiones} con 200", codigos.count(200) == peticiones)  # fmt: skip
    despues = k.esperar_replicas(2, sin=victima)
    s.evidencia("Pods después", despues)
    s.comprobar(e, f"el pod se recreó: 2 réplicas Ready y {victima} ya no está", len(despues) == 2 and victima not in despues)  # fmt: skip


# ---------------------------------------------------------------------------------------------
# HU-INV-06 · Lotes de estado en paralelo sin perder consistencia
# ---------------------------------------------------------------------------------------------
WORKERS_COMPARADOS = (1, 8)
# Floci: PostgreSQL con max_connections=10 (20-postgres.yaml) compartido por 2 réplicas, y la
# API exige WORKERS ≤ DB_MAX_CONEXIONES. Con 8 serían 2 × 8 = 16 conexiones; con 4, 2 × 4 = 8.
WORKERS_COMPARADOS_FLOCI = (1, 4)
VARIABLES_WORKERS = ("WORKERS", "DB_MAX_CONEXIONES")
TAMANO_LOTE_HU_06 = 100  # el máximo del contrato
# La carrera: el evento nuevo y uno más viejo sobre el mismo activo, en lotes distintos.
NUEVO, VIEJO = ("en_mantenimiento", estados.POSTERIOR), ("fuera_de_servicio", "2026-11-29T14:00:30Z")
# Ronda → cuál sale primero; "a la vez" los suelta juntos con una barrera.
ORDENES = ("viejo primero", "nuevo primero", "a la vez", "viejo primero", "nuevo primero", "a la vez")
RETRASO_S = 0.3


def _lote_hu_06(ids: list[str]) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    """Estados iniciales, cambios y resultados esperados de un lote de 100 que usa los seis
    resultados posibles (el último id no existe en el catálogo)."""
    inicial, posterior, anterior = estados.INICIAL, estados.POSTERIOR, estados.ANTERIOR
    plantilla = [  # (estado inicial, estado pedido, marca, resultado)
        ("operativo", "en_mantenimiento", posterior, "actualizado"),
        ("operativo", "operativo", inicial, "sin_cambios"),
        ("operativo", "fuera_de_servicio", anterior, "anterior"),
        ("operativo", "en_mantenimiento", inicial, "conflicto"),
        ("fuera_de_servicio", "operativo", posterior, "transicion_invalida"),
        ("operativo", "fuera_de_servicio", posterior, "actualizado"),
    ]
    filas = [plantilla[i % len(plantilla)] for i in range(len(ids) - 1)]
    cambios = [estados.cambio(id_, f[1], f[2]) for id_, f in zip(ids, filas)]
    cambios.append(estados.cambio(ids[-1], "en_mantenimiento", posterior))
    return [f[0] for f in filas], cambios, [f[3] for f in filas] + ["desconocido"]


def _destino_hu_06(c: Contexto) -> tuple[BaseDeDatos | None, ApiReconfigurable | None, str]:
    """La base de datos y el reinicio de la API que corresponden a la URL de la demo."""
    if c.kubectl is not None and "/services/inventario" in c.config.url:
        motivo = c.kubectl.disponible()
        if motivo:
            return None, None, motivo
        return infra.PostgresFloci(), c.kubectl, "Floci (2 réplicas detrás del Service)"
    if isinstance(c.entorno, DockerLocal) and c.entorno.disponible:
        return c.entorno, c.entorno, "docker compose local"
    if c.entorno.disponible:  # pruebas: un entorno en proceso
        return c.entorno, None, "entorno de pruebas"
    return None, None, c.entorno.motivo


def hu_06(c: Contexto) -> None:
    s = c.salida
    s.titulo("HU-INV-06 · Lotes de estado en paralelo sin perder consistencia")
    s.nota("Como Voltrix requiero que los lotes de estado se procesen en paralelo sin perder")
    s.nota("consistencia: el resultado no depende del número de workers ni del orden de llegada.")
    bd, api, donde = _destino_hu_06(c)
    if bd is None:
        s.comprobar("HU-INV-06", f"Se requiere la base de datos de la API (compose local o --floci): {donde}", False)  # fmt: skip
        return
    s.nota(f"API y base de datos: {donde}.")
    try:
        if c.toca(1) or c.toca(4):
            _secuencial_vs_paralelo(c, bd, api)
        if c.toca(2):
            _carrera_hu_06(c, bd, 2, "HU-06 · Criterio 2", c.api, c.api, "la API")
        if c.toca(3):
            _carrera_entre_replicas(c, bd)
    except (KeyError, RuntimeError, ValueError, httpx.HTTPError) as error:
        s.comprobar("HU-INV-06", f"Evidencia en PostgreSQL: {error}", False)
    if c.toca(5):
        _error_transitorio(c)
    if c.toca(6) or c.toca(7):
        s.criterio(6, "Benchmark 1k/10k/50k × 1/2/4/8/16 workers y explicación del punto de saturación (7).")  # fmt: skip
        s.omitir("HU-06 · Criterios 6 y 7", "speedup y saturación", "los mide el benchmark: benchmarks/RESULTADOS.md (T-INV-05)")  # fmt: skip
        s.pausa()


def _foto(bd: BaseDeDatos, planta: str) -> list[list[str]]:
    return bd.sql(
        "SELECT id, estado, to_char(actualizado_en AT TIME ZONE 'UTC', "
        """'YYYY-MM-DD"T"HH24:MI:SS"Z"') FROM activos """
        f"WHERE planta_id = '{planta}' ORDER BY id"
    )


def _huella(valor: Any) -> str:
    return hashlib.sha256(json.dumps(valor, sort_keys=True).encode()).hexdigest()[:12]


def _secuencial_vs_paralelo(c: Contexto, bd: BaseDeDatos, api: ApiReconfigurable | None) -> None:
    s = c.salida
    comparados = WORKERS_COMPARADOS_FLOCI if isinstance(api, infra.Kubectl) else WORKERS_COMPARADOS
    s.criterio(1, f"El mismo lote con {comparados[0]} worker y con {comparados[1]} workers → resultados, "
                  "resumen y estado final en la base de datos idénticos.")  # fmt: skip
    if comparados != WORKERS_COMPARADOS:
        s.nota("En Floci se compara 1 contra 4: PostgreSQL acepta 10 conexiones y las 2 réplicas "
               "abren hasta DB_MAX_CONEXIONES cada una (2 × 8 = 16 no cabe; 2 × 4 = 8 sí).")  # fmt: skip
    if api is None:
        s.omitir("HU-06 · Criterio 1", "reiniciar la API con otro número de workers", "este entorno no permite reiniciar la API")  # fmt: skip
        return
    originales = api.variables_api(VARIABLES_WORKERS)
    s.nota("Configuración actual de la API: " + ", ".join(f"{k}={v or 'por defecto'}" for k, v in originales.items()))  # fmt: skip
    total = TAMANO_LOTE_HU_06 - 1
    with estados.activos_de_prueba(bd, ["operativo"] * total, historia="06") as (planta, ids):
        iniciales, cambios, esperados = _lote_hu_06(ids)
        fuera = ", ".join(f"'{id_}'" for id_, e in zip(ids, iniciales) if e == "fuera_de_servicio")
        reponer = (f"UPDATE activos SET estado = CASE WHEN id IN ({fuera}) THEN 'fuera_de_servicio' "
                   f"ELSE 'operativo' END, actualizado_en = '{estados.INICIAL}' WHERE planta_id = '{planta}'")  # fmt: skip
        s.nota(f"Catálogo de prueba: planta {planta} con {total} activos; el lote trae {len(cambios)} cambios (uno con id inexistente).")  # fmt: skip
        s.evidencia("Primeros cambios del lote", [json.dumps(x, ensure_ascii=False) for x in cambios[:6]] + ["…"])  # fmt: skip
        corridas: dict[int, dict[str, Any]] = {}
        try:
            for workers in comparados:
                variables = {"WORKERS": str(workers), "DB_MAX_CONEXIONES": str(max(workers, 4))}
                s.comando(api.texto_reiniciar(variables), f"Reiniciar la API con {workers} worker(s)")
                if not api.reiniciar_api(variables):
                    s.comprobar("HU-06 · Criterio 1", f"la API reinició con WORKERS={workers}", False)
                    return
                bd.sql(reponer)  # el mismo catálogo en cada corrida
                s.comando(bd.texto_sql(reponer), "Mismo catálogo de partida")
                s.solicitud(c.telemetria.etiqueta, "POST", estados.RUTA, {"cambios": f"[{len(cambios)} cambios]"})  # fmt: skip
                r = c.api.enviar("POST", estados.RUTA, c.telemetria.codigo, {"cambios": cambios})
                cuerpo = estados.cuerpo(r)
                s.linea(f"   ◀ {r.estado}  ({r.ms:.0f} ms)  workers={cuerpo.get('workers')} duracionMs={cuerpo.get('duracionMs')}")  # fmt: skip
                corridas[workers] = {
                    "r": r, "cuerpo": cuerpo, "foto": _foto(bd, planta),
                    "correcto": estados.lote_coincide(r, cambios, esperados),
                }  # fmt: skip
        finally:
            s.comando(api.texto_reiniciar(originales), "Devolver la API a su configuración")
            if not api.reiniciar_api(originales):
                s.comprobar("HU-06 · Criterio 1", "la API volvió a su configuración original", False)
    if len(corridas) < len(comparados):
        return

    uno, ocho = (corridas[w] for w in comparados)
    filas = [("", *(f"WORKERS={w}" for w in comparados))]
    filas.append(("HTTP", *(str(x["r"].estado) for x in (uno, ocho))))
    filas.append(("workers (respuesta)", *(str(x["cuerpo"].get("workers")) for x in (uno, ocho))))
    filas.append(("duracionMs", *(str(x["cuerpo"].get("duracionMs")) for x in (uno, ocho))))
    for tipo in estados.TIPOS_RESULTADO:
        filas.append((f"resumen.{tipo}", *(str((x["cuerpo"].get("resumen") or {}).get(tipo)) for x in (uno, ocho))))  # fmt: skip
    filas.append(("huella de resultados", *(_huella(x["cuerpo"].get("resultados")) for x in (uno, ocho))))
    filas.append(("huella de la BD final", *(_huella(x["foto"]) for x in (uno, ocho))))
    ancho = max(len(f[0]) for f in filas)
    s.evidencia("Comparación lado a lado (huella = sha256 de los resultados o de las filas)",
                [f"{f[0]:<{ancho}}  {f[1]:>14}  {f[2]:>14}" for f in filas])  # fmt: skip
    if c.toca(1):
        e = "HU-06 · Criterio 1"
        s.comprobar(e, "cada corrida responde 200 con los resultados esperados, en orden", uno["correcto"] and ocho["correcto"])  # fmt: skip
        s.comprobar(e, f"mismos resultados y mismo resumen con {comparados[0]} y con {comparados[1]} workers", (
            uno["cuerpo"].get("resultados") == ocho["cuerpo"].get("resultados")
            and uno["cuerpo"].get("resumen") == ocho["cuerpo"].get("resumen")
        ))
        s.comprobar(e, f"mismo estado final en PostgreSQL ({len(uno['foto'])} filas)", uno["foto"] == ocho["foto"] and bool(uno["foto"]))  # fmt: skip
        s.pausa()
    if c.toca(4):
        e = "HU-06 · Criterio 4"
        s.criterio(4, "`workers` = min(WORKERS, tamaño del lote) y `duracionMs` > 0.")
        for w, x in zip(comparados, (uno, ocho)):
            esperado = min(w, len(cambios))
            s.comprobar(e, f"WORKERS={w}: workers={x['cuerpo'].get('workers')} (se esperaba {esperado}), duracionMs={x['cuerpo'].get('duracionMs')}",  # fmt: skip
                        x["cuerpo"].get("workers") == esperado and (x["cuerpo"].get("duracionMs") or 0) > 0)  # fmt: skip
        s.nota("El pool no supera su límite: la API no arranca si WORKERS > DB_MAX_CONEXIONES (app/core/config.go).")  # fmt: skip
        s.pausa()


def _carrera_hu_06(
    c: Contexto, bd: BaseDeDatos, numero: int, e: str,
    cliente_nuevo: ClienteApi, cliente_viejo: ClienteApi, quien: str,
    clientes_por_ronda: Callable[[int], tuple[ClienteApi, ClienteApi, str]] | None = None,
) -> None:  # fmt: skip
    """Dos lotes con el mismo activo: uno con el evento nuevo y otro con uno más viejo."""
    s = c.salida
    if numero == 2:
        s.criterio(2, "Dos lotes concurrentes sobre el mismo activo → queda el evento válido más "
                      "reciente, sin importar el orden de llegada.")  # fmt: skip
    s.evidencia("Los dos lotes de cada ronda (un activo propio por ronda, operativo desde las 14:00:00Z)", [
        f"nuevo: {NUEVO[0]} @ {NUEVO[1]}", f"viejo: {VIEJO[0]} @ {VIEJO[1]}",
        f"orden de salida por ronda: {', '.join(ORDENES)} (retraso {RETRASO_S}s)",
    ])  # fmt: skip
    with estados.activos_de_prueba(bd, ["operativo"] * len(ORDENES), historia="06") as (planta, ids):
        filas, correcto, viejo_aplicado = [], True, 0
        for ronda, (id_, orden) in enumerate(zip(ids, ORDENES), start=1):
            nuevo_c, viejo_c, ruta_txt = (clientes_por_ronda(ronda) if clientes_por_ronda
                                          else (cliente_nuevo, cliente_viejo, quien))  # fmt: skip
            barrera = threading.Barrier(2)
            respuestas: dict[str, Respuesta] = {}

            def enviar(nombre: str, cliente: ClienteApi, estado: str, marca: str, espera: float) -> None:  # noqa: E501
                barrera.wait()
                time.sleep(espera)
                respuestas[nombre] = cliente.enviar("POST", estados.RUTA, c.telemetria.codigo,
                                                    {"cambios": [estados.cambio(id_, estado, marca)]})  # fmt: skip

            hilos = [
                threading.Thread(target=enviar, args=("nuevo", nuevo_c, *NUEVO, RETRASO_S if orden == "viejo primero" else 0)),  # fmt: skip
                threading.Thread(target=enviar, args=("viejo", viejo_c, *VIEJO, RETRASO_S if orden == "nuevo primero" else 0)),  # fmt: skip
            ]
            for h in hilos:
                h.start()
            for h in hilos:
                h.join(30)
            res = {k: (estados.resultados(v) or [{}])[0].get("resultado") for k, v in respuestas.items()}
            final = bd.sql(
                "SELECT estado, to_char(actualizado_en AT TIME ZONE 'UTC', "
                f"""'YYYY-MM-DD"T"HH24:MI:SS"Z"') FROM activos WHERE id = '{id_}'"""
            )  # fmt: skip
            ok = (final == [[NUEVO[0], NUEVO[1]]] and res.get("nuevo") == "actualizado"
                  and res.get("viejo") in ("actualizado", "anterior"))  # fmt: skip
            viejo_aplicado += res.get("viejo") == "actualizado"
            correcto &= ok
            filas.append(f"ronda {ronda} · {orden:<13} · {ruta_txt:<22} · viejo → {res.get('viejo')!s:<11} · nuevo → {res.get('nuevo')!s:<11} · BD: {' @ '.join(final[0]) if final else '?'} {'✓' if ok else '✗'}")  # fmt: skip
        consulta = f"SELECT id, estado, actualizado_en FROM activos WHERE planta_id = '{planta}' ORDER BY id"
        s.comando(bd.texto_sql(consulta), "Evidencia en la base de datos (una fila por ronda)")
        s.evidencia("Resultado de cada ronda", filas)
    s.nota(f"En {viejo_aplicado} de {len(ORDENES)} rondas el lote viejo llegó primero y se aplicó; "
           "el nuevo lo reemplazó después. En las demás el viejo respondió «anterior».")  # fmt: skip
    s.comprobar(e, f"en las {len(ORDENES)} rondas queda {NUEVO[0]} @ {NUEVO[1]} (el evento más reciente)", correcto)  # fmt: skip
    s.comprobar(e, "se probaron los dos órdenes de llegada (el viejo antes y después del nuevo)",
                0 < viejo_aplicado < len(ORDENES))  # fmt: skip
    s.pausa()


def _carrera_entre_replicas(c: Contexto, bd: BaseDeDatos) -> None:
    s = c.salida
    e = "HU-06 · Criterio 3"
    s.criterio(3, "El criterio 2 se cumple entre las 2 réplicas de Floci: cada lote entra por un pod distinto.")  # fmt: skip
    k = _floci(c, e, "carrera entre las 2 réplicas")
    if k is None:
        return
    if not isinstance(bd, infra.PostgresFloci):
        bd = infra.PostgresFloci()
    pods = k.pods_listos()
    if len(pods) < 2:
        s.comprobar(e, f"hay 2 réplicas Ready para la prueba (hay {len(pods)})", False)
        return
    a, b = pods[:2]
    s.nota(f"Un port-forward por pod (no por el Service): A = {a}, B = {b}. El evento nuevo alterna de réplica.")  # fmt: skip
    s.comando(f"{k.texto('port-forward', f'pod/{a}', ':8080')}\n{k.texto('port-forward', f'pod/{b}', ':8080')}", "Comandos")  # fmt: skip
    with k.port_forward(a) as url_a, k.port_forward(b) as url_b, \
            httpx.Client(base_url=url_a, timeout=20) as ha, httpx.Client(base_url=url_b, timeout=20) as hb:  # fmt: skip
        pa, pb = ClienteApi(ha), ClienteApi(hb)

        def por_ronda(ronda: int) -> tuple[ClienteApi, ClienteApi, str]:
            return (pa, pb, "nuevo→A, viejo→B") if ronda % 2 else (pb, pa, "nuevo→B, viejo→A")

        _carrera_hu_06(c, bd, 3, e, pa, pb, "", clientes_por_ronda=por_ronda)


def _error_transitorio(c: Contexto) -> None:
    s = c.salida
    e = "HU-06 · Criterio 5"
    s.criterio(5, "Un error transitorio en un cambio solo afecta a ese cambio; el lote nunca queda a "
                  "medias sin informar.")  # fmt: skip
    s.nota("No se puede provocar un error transitorio de PostgreSQL en un solo cambio desde fuera:")
    s.nota("lo prueban las pruebas del núcleo de lotes, que el CI corre con -race en cada PR.")
    comando = ["go", "test", "-race", "-count=1", "-run", "TestReintentaErrorTransitorio|TestErrorDetieneElLote", "./app/business/workers/"]  # fmt: skip
    s.comando(shlex.join(comando), "Pruebas del núcleo de lotes")
    if not (Path.cwd() / "app" / "business" / "workers").is_dir():
        s.omitir(e, "go test del núcleo de lotes", "ejecute la demo desde la raíz del repositorio")
        return
    try:
        r = subprocess.run(comando, capture_output=True, text=True, check=False, timeout=300)  # noqa: S603
    except FileNotFoundError:
        s.omitir(e, "go test del núcleo de lotes", "Go no está instalado aquí; el CI corre estas pruebas con -race en cada PR (T-INV-12)")
        return
    except TimeoutExpired:
        s.comprobar(e, "go test del núcleo de lotes terminó a tiempo", False)
        return
    s.evidencia("go test", (r.stdout + r.stderr).strip().splitlines()[-4:])
    s.comprobar(e, "reintento del error transitorio y lote detenido con error informado: PASS", r.returncode == 0)  # fmt: skip
    s.pausa()


# ---------------------------------------------------------------------------------------------
# Registro de historias: para agregar una, escriba hu_NN(c) y súmela aquí.
HISTORIAS: dict[str, Callable[[Contexto], None]] = {
    "01": hu_01,
    "02": hu_02,
    "03": hu_03,
    "04": hu_04,
    "05": hu_05,
    "06": hu_06,
    "07": hu_07,
    "08": hu_08,
}
PENDIENTES: tuple[str, ...] = ()


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m scripts.demo.criterios",
        description="Demo por criterios de aceptación de una historia de usuario de Inventario.",
        parents=[crear_parser(add_help=False)],
    )
    p.add_argument("--hu", required=True, help=f"Historia: {', '.join(HISTORIAS)} o todas")
    p.add_argument("--json", action="store_true", help="Mostrar el cuerpo completo de cada respuesta")
    p.add_argument("--solo", default="", help="Solo estos criterios, separados por comas (ej. 3,4)")
    p.add_argument("--sin-parar-bd", action="store_true", help="No detener PostgreSQL (criterio del 503)")  # fmt: skip
    hu08 = p.add_argument_group("HU-INV-08 (EC2 y Floci)")
    hu08.add_argument("--ssh", metavar="USUARIO@HOST", help="Entrar a la EC2 por SSH (swap, memoria, puertos, volumen); solo lectura")  # fmt: skip
    hu08.add_argument("--ssh-llave", metavar="RUTA", help="Llave privada para --ssh")
    hu08.add_argument("--floci", action="store_true", help="Comprobar Floci con el kubectl de esta terminal (antes: source infra/floci/entorno.sh)")  # fmt: skip
    hu08.add_argument("--sin-borrar-pod", action="store_true", help="No borrar un pod de la API en Floci (criterio 6)")  # fmt: skip
    return p


def main(
    argv: Sequence[str] | None = None,
    http: httpx.Client | None = None,
    entorno: Entorno | None = None,
    escribir: Callable[[str], None] = print,
    leer: Callable[[str], str] = input,
) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    config = configuracion_de(args)
    salida = Salida(
        color=config.color and sys.stdout.isatty(),
        pausar=not config.rapido and sys.stdin.isatty(),
        escribir=escribir,
        leer=leer,
        json_completo=args.json,
    )
    hu = args.hu.strip().lower()
    if hu.isdigit():
        hu = hu.zfill(2)
    if hu in PENDIENTES:
        salida.linea(f"✗ HU-INV-{hu} aún no implementada en la demo (hoy: {', '.join(HISTORIAS)}).")
        return SIN_EJECUTAR
    if hu != "todas" and hu not in HISTORIAS:
        salida.linea(f"✗ Historia desconocida: {args.hu}. Use {', '.join(HISTORIAS)} o todas.")
        return SIN_EJECUTAR
    if not re.fullmatch(r"[\d,\s]*", args.solo):
        salida.linea(f"✗ --solo espera números separados por comas (recibió {args.solo!r}).")
        return SIN_EJECUTAR
    solo = {int(x) for x in args.solo.split(",") if x.strip().isdigit()}
    if args.floci:
        # Sin `source infra/floci/entorno.sh` (por ejemplo en fish), kubectl no sabe llegar a Floci.
        agregadas = infra.entorno_floci(Path.cwd(), os.environ)  # type: ignore[arg-type]
        if agregadas:
            salida.nota("Entorno de Floci cargado por la demo (como infra/floci/entorno.sh): "
                        + ", ".join(agregadas))  # fmt: skip
    with ExitStack() as pila:
        # --floci sin --url ni DEMO_URL: la API es la de Floci, por kubectl proxy hacia el Service
        # (como infra/floci/abrir-api.sh), abierto solo mientras dura la demo.
        if args.floci and http is None and not (args.url or os.environ.get("DEMO_URL")):
            try:
                config = dataclasses.replace(config, url=pila.enter_context(infra.Kubectl().proxy()))
            except (OSError, RuntimeError) as error:
                salida.linea(f"✗ No se pudo abrir kubectl proxy hacia Floci: {error}")
                salida.linea("  ¿Floci arriba y `source infra/floci/entorno.sh` en esta terminal?")
                return SIN_EJECUTAR
        return _ejecutar(args, config, salida, hu, solo, http, entorno)


def _ejecutar(
    args: argparse.Namespace,
    config: Configuracion,
    salida: Salida,
    hu: str,
    solo: set[int],
    http: httpx.Client | None,
    entorno: Entorno | None,
) -> int:
    cliente = http or httpx.Client(base_url=config.url, timeout=20)
    api = ClienteApi(cliente)
    contexto = Contexto(
        config, salida, api,
        entorno or DockerLocal(Path.cwd(), config.compose_proyecto, config.compose_archivos, config.url),
        solo, Telemetria(api, salida), Reportes(api, salida), Pronostico(api, salida),
        Mantenimiento(api, salida), parar_bd=not args.sin_parar_bd,
        ssh=infra.Ec2Ssh(args.ssh, args.ssh_llave) if args.ssh else None,
        kubectl=infra.Kubectl() if args.floci else None, borrar_pod=not args.sin_borrar_pod,
    )  # fmt: skip
    seleccion = list(HISTORIAS) if hu == "todas" else [hu]
    try:
        salida.linea("═" * 68)
        salida.linea(f"  Inventario de Activos · Demo por criterios · API: {config.url}")
        salida.linea("═" * 68)
        salida.comando(f"export DEMO_URL={config.url}", "Preparación para copiar los curl de ejemplo")
        if contexto.entorno.disponible:
            salida.nota(f"docker compose local: {contexto.entorno.texto('ps')}")
        else:
            salida.nota(f"docker compose local no disponible: {contexto.entorno.motivo}")
        r = api.enviar("GET", "/health")
        if r.estado != 200:
            salida.linea(f"✗ La API no responde como se espera (GET /health → {r.estado} {r.cuerpo})")
            return SIN_EJECUTAR
        for clave in seleccion:
            salida.linea()
            HISTORIAS[clave](contexto)
    except httpx.TransportError:
        salida.linea(f"✗ No se pudo conectar a {config.url}. ¿Está levantada la API? "
                     "(docker compose up -d --build --wait)")  # fmt: skip
        return SIN_EJECUTAR
    finally:
        if http is None:
            cliente.close()
    return CORRECTO if salida.resumen() else COMPROBACION_FALLIDA


if __name__ == "__main__":
    raise SystemExit(main())
