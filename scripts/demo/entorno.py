"""Acceso al entorno local de Docker: SQL de evidencia, parar/iniciar PostgreSQL y registros.

La demo por criterios necesita mirar dentro del servicio (la base de datos y los registros) y,
para el criterio de PostgreSQL caído, detener la base un momento. Con el `docker compose` local
se hace con `docker compose -p <proyecto> -f <archivo> ...`. Si la API está en otra máquina
(EC2) o no hay Docker, el entorno queda "no disponible" y esos criterios se omiten.
"""

import json
import os
import shlex
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

_HOSTS_LOCALES = ("localhost", "127.0.0.1", "::1")


class BaseDeDatos(Protocol):
    """El PostgreSQL que atiende a la API: el del compose local o el del StatefulSet de Floci."""

    disponible: bool
    motivo: str  # por qué no está disponible ("" si lo está)

    def texto_sql(self, consulta: str) -> str: ...

    def sql(self, consulta: str) -> list[list[str]]: ...


class ApiReconfigurable(Protocol):
    """Reinicia la API con otras variables (HU-INV-06: WORKERS y DB_MAX_CONEXIONES)."""

    def variables_api(self, nombres: Sequence[str]) -> dict[str, str | None]:
        """Los valores fijados hoy (None = el valor por defecto del despliegue)."""
        ...

    def texto_reiniciar(self, variables: dict[str, str | None]) -> str: ...

    def reiniciar_api(self, variables: dict[str, str | None]) -> bool:
        """Reinicia la API con `variables` (None quita la variable) y espera a que esté lista."""
        ...


class Entorno(BaseDeDatos, Protocol):
    """Lo que la demo pide al entorno; en las pruebas lo reemplaza una versión en proceso."""

    def texto(self, *args: str) -> str:
        """El comando `docker compose ...` tal como se escribe en la terminal, para mostrarlo."""
        ...

    def registros(self) -> str: ...

    def registros_bd(self, desde: str) -> str:
        """Logs de PostgreSQL desde un instante RFC 3339 (`docker compose logs --since`)."""
        ...

    def identidad_api(self) -> str: ...

    def parar_bd(self) -> bool: ...

    def iniciar_bd(self) -> bool: ...


class DockerLocal:
    def __init__(
        self,
        raiz: Path,
        proyecto: str,
        archivos: Sequence[str],
        url: str,
        servicio: str = "api",
        base: str = "db",
    ) -> None:
        self._raiz = raiz
        self._prefijo = ["-p", proyecto, *[x for a in archivos for x in ("-f", a)]]
        self._servicio = servicio
        self._base = base
        self.motivo = self._detectar(url, archivos)
        self.disponible = not self.motivo

    def _detectar(self, url: str, archivos: Sequence[str]) -> str:
        if urlsplit(url).hostname not in _HOSTS_LOCALES:
            return "la API no es local; el docker compose de esta máquina no es el que la atiende"
        faltan = [a for a in archivos if not (self._raiz / a).exists()]
        if faltan:
            return f"no existe el archivo de compose {', '.join(faltan)}"
        try:
            r = self._compose("ps", "-q", self._servicio, espera_s=15)
        except FileNotFoundError:
            return "no hay docker instalado en esta máquina"
        except (OSError, subprocess.TimeoutExpired) as error:
            return f"docker compose no responde ({error})"
        if r.returncode != 0:
            detalle = (r.stderr.strip().splitlines() or ["sin detalle"])[-1]
            return f"docker compose falló: {detalle[:160]}"
        if not r.stdout.strip():
            return f"el servicio «{self._servicio}» no está corriendo en el proyecto {self._prefijo[1]}"
        return ""

    def _compose(
        self, *args: str, entrada: str | None = None, espera_s: float = 60
    ) -> subprocess.CompletedProcess[str]:
        # El compose exige POSTGRES_PASSWORD solo para interpolar el archivo. Para ps, exec,
        # stop, start y logs no se usa (no se recrean contenedores), así que basta un valor
        # cualquiera si no está definida.
        entorno = {**os.environ}
        entorno.setdefault("POSTGRES_PASSWORD", "no-usada-por-la-demo")
        return subprocess.run(  # noqa: S603 - comando fijo, sin entrada del usuario
            ["docker", "compose", *self._prefijo, *args],
            cwd=self._raiz, input=entrada, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            check=False, timeout=espera_s, env=entorno,
        )  # fmt: skip

    def texto(self, *args: str) -> str:
        return shlex.join(["docker", "compose", *self._prefijo, *args])

    def texto_sql(self, consulta: str) -> str:
        return (
            self.texto("exec", "-T", self._base, "psql", "-U", "inventario", "-d", "inventario")
            + f" -c {shlex.quote(consulta)}"
        )

    def sql(self, consulta: str) -> list[list[str]]:
        r = self._compose(
            "exec", "-T", self._base,
            "psql", "-U", "inventario", "-d", "inventario", "-tA", "-F", "|", "-v", "ON_ERROR_STOP=1",
            entrada=consulta,
        )  # fmt: skip
        if r.returncode != 0:
            raise RuntimeError(f"La consulta falló: {r.stderr.strip()[:200]}")
        return [linea.split("|") for linea in r.stdout.splitlines() if linea]

    def registros(self) -> str:
        r = self._compose("logs", "--no-color", "--tail", "2000", self._servicio)
        return r.stdout + r.stderr

    def registros_bd(self, desde: str) -> str:
        r = self._compose("logs", "--no-color", "--since", desde, self._base)
        return r.stdout + r.stderr

    def identidad_api(self) -> str:
        contenedor = self._compose("ps", "-q", self._servicio, espera_s=10)
        id_ = contenedor.stdout.strip()
        if contenedor.returncode != 0 or not id_:
            raise RuntimeError("No se pudo identificar el contenedor de la API.")
        estado = subprocess.run(
            ["docker", "inspect", "--format", "{{.Id}} {{.State.StartedAt}}", id_],
            cwd=self._raiz, capture_output=True, text=True, check=False, timeout=10,
        )
        if estado.returncode != 0 or not estado.stdout.strip():
            raise RuntimeError("No se pudo comprobar cuándo arrancó la API.")
        return estado.stdout.strip()

    def parar_bd(self) -> bool:
        return self._compose("stop", self._base).returncode == 0

    def _env_api(self) -> dict[str, str]:
        id_ = self._compose("ps", "-q", self._servicio, espera_s=10).stdout.strip()
        if not id_:
            raise RuntimeError("No se encontró el contenedor de la API.")
        r = subprocess.run(
            ["docker", "inspect", "--format", "{{json .Config.Env}}", id_],
            cwd=self._raiz, capture_output=True, text=True, check=False, timeout=10,
        )
        if r.returncode != 0:
            raise RuntimeError("No se pudo leer la configuración de la API.")
        return dict(x.split("=", 1) for x in json.loads(r.stdout) if "=" in x)

    def variables_api(self, nombres: Sequence[str]) -> dict[str, str | None]:
        env = self._env_api()
        return {n: env.get(n) for n in nombres}

    def texto_reiniciar(self, variables: dict[str, str | None]) -> str:
        previo = " ".join(f"{k}={v}" for k, v in variables.items() if v is not None)
        comando = self.texto("up", "-d", "--no-deps", "--no-build", "--wait", self._servicio)
        return f"{previo} {comando}".strip()

    def reiniciar_api(self, variables: dict[str, str | None]) -> bool:
        """Recrea solo el contenedor de la API con estas variables y espera a que esté sano.

        La contraseña de PostgreSQL se toma del contenedor que ya corre (la base se inicializó
        con ella), así que no hace falta tenerla en la terminal ni se muestra.
        """
        contrasena = self._env_api().get("PGPASSWORD", "")
        entorno = {**os.environ, "POSTGRES_PASSWORD": contrasena}
        for nombre, valor in variables.items():
            if valor is None:
                entorno.pop(nombre, None)  # vuelve el valor por defecto del compose
            else:
                entorno[nombre] = valor
        r = subprocess.run(  # noqa: S603 - comando fijo
            ["docker", "compose", *self._prefijo, "up", "-d", "--no-deps", "--no-build", "--wait",
             self._servicio],
            cwd=self._raiz, capture_output=True, text=True, check=False, timeout=180, env=entorno,
        )  # fmt: skip
        return r.returncode == 0

    def iniciar_bd(self) -> bool:
        if self._compose("start", self._base).returncode != 0:
            return False
        for _ in range(30):  # espera a que acepte consultas
            try:
                self.sql("select 1")
                return True
            except (RuntimeError, subprocess.TimeoutExpired):
                time.sleep(2)
        return False
