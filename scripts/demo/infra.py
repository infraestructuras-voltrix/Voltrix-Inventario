"""Acceso a la infraestructura para la demo de HU-INV-08: SSH a la EC2, kubectl de Floci y puertos.

En la EC2 solo se leen datos (`swapon`, `free`, `docker inspect`, `docker stats`, `ss`): nada se
reinicia ni se borra. En Floci, el criterio 6 sí cambia cosas, porque es lo que pide comprobar:
escribe un estado por una réplica (y lo deja como estaba) y borra un pod para ver que se recrea.
Sin `--ssh` o `--floci` estos pasos no se ejecutan y los criterios salen como omitidos.
"""

import json
import os
import re
import shlex
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

Ejecutor = Callable[[Sequence[str], float], subprocess.CompletedProcess[str]]

NAMESPACE = "inventario"
SELECTOR_API = "app.kubernetes.io/name=inventario,app.kubernetes.io/component=api"
# Archivos que nunca deben estar en git (CLAUDE.md, .gitignore de la raíz y de infra/floci).
SECRETOS_EN_GIT = re.compile(
    r"(^|/)\.env$|(^|/)credenciales$|(^|/)kubeconfig$|\.tfstate(\.|$)|\.pem$"
)


def ejecutar(args: Sequence[str], espera_s: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - comandos fijos armados por la demo
        list(args), capture_output=True, text=True, check=False, timeout=espera_s
    )


def puerto_abierto(host: str, puerto: int, espera_s: float = 3) -> bool:
    """True si el puerto acepta conexiones TCP desde esta máquina."""
    try:
        with socket.create_connection((host, puerto), timeout=espera_s):
            return True
    except OSError:
        return False


def fecha_docker(texto: str) -> datetime | None:
    """`2026-12-03T02:33:05.123456789Z` (Docker) → datetime con zona; None si no se entiende."""
    m = re.fullmatch(
        r"\s*(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?\s*(Z|[+-]\d\d:?\d\d)?\s*", texto
    )
    if not m:
        return None
    zona = (m.group(2) or "Z").replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(m.group(1) + zona)
    except ValueError:
        return None


def archivos_secretos_en_git(raiz: Path, ejecutor: Ejecutor = ejecutar) -> list[str] | None:
    """Archivos versionados que parecen secretos; None si no se pudo consultar git."""
    try:
        r = ejecutor(["git", "-C", str(raiz), "ls-files"], 30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return [a for a in r.stdout.splitlines() if SECRETOS_EN_GIT.search(a)]


# ---------------------------------------------------------------------------------------------
# EC2 por SSH
# ---------------------------------------------------------------------------------------------
@dataclass
class Ec2Ssh:
    destino: str  # usuario@host
    llave: str | None = None
    directorio: str = "voltrix-inventario"  # en el home del usuario (EC2_DIRECTORIO del CD)
    ejecutor: Ejecutor = ejecutar

    def argumentos(self, comando: str) -> list[str]:
        base = [
            "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=accept-new",
        ]  # fmt: skip
        if self.llave:
            base += ["-i", self.llave]
        return [*base, self.destino, comando]

    def texto(self, comando: str) -> str:
        return shlex.join(self.argumentos(comando))

    def correr(self, comando: str) -> subprocess.CompletedProcess[str]:
        return self.ejecutor(self.argumentos(comando), 60)

    # Comandos remotos (solo lectura) -------------------------------------------------------
    @property
    def cmd_memoria(self) -> str:
        return "swapon --show --noheadings; echo ---; free -m"

    def cmd_logs_api(self, desde: str = "15m") -> str:
        return f"cd ~/{self.directorio} && docker compose logs --no-color --since {desde} api"

    @property
    def cmd_contenedores(self) -> str:
        formato = "{{.Name}}|{{.HostConfig.Memory}}|{{.HostConfig.RestartPolicy.Name}}|{{.State.StartedAt}}"  # fmt: skip
        return (
            f"cd ~/{self.directorio} && docker inspect --format '{formato}' $(docker compose ps -q)"
            " && echo --- && docker stats --no-stream --format '{{.Name}}|{{.MemUsage}}'"
        )

    @property
    def cmd_puertos(self) -> str:
        return "ss -tlnH"

    def cmd_volumen(self, proyecto: str = "voltrix-inventario") -> str:
        return f"docker volume inspect {proyecto}_pgdata --format '{{{{.Name}}}}|{{{{.CreatedAt}}}}'"


@dataclass(frozen=True)
class Contenedor:
    nombre: str
    memoria_bytes: int
    reinicio: str
    iniciado: datetime | None


def leer_contenedores(salida: str) -> tuple[list[Contenedor], dict[str, str]]:
    """Separa `docker inspect` (límites) y `docker stats` (uso) de cmd_contenedores."""
    inspect, _, stats = salida.partition("---")
    contenedores = []
    for linea in inspect.strip().splitlines():
        partes = linea.strip().split("|")
        if len(partes) != 4:
            continue
        nombre, memoria, reinicio, inicio = partes
        contenedores.append(Contenedor(
            nombre.lstrip("/"), int(memoria) if memoria.isdigit() else 0, reinicio, fecha_docker(inicio),
        ))  # fmt: skip
    uso = {}
    for linea in stats.strip().splitlines():
        nombre, _, mem = linea.partition("|")
        if mem:
            uso[nombre.strip()] = mem.strip()
    return contenedores, uso


def servicio_de(contenedor: str) -> str:
    """`voltrix-inventario-api-1` → `api`."""
    partes = contenedor.rsplit("-", 2)
    return partes[1] if len(partes) == 3 else contenedor


# ---------------------------------------------------------------------------------------------
# Floci (kubectl de esta terminal: source infra/floci/entorno.sh)
# ---------------------------------------------------------------------------------------------
def entorno_floci(raiz: Path, entorno: dict[str, str]) -> list[str]:
    """Si la terminal no cargó infra/floci/entorno.sh (fish, otra terminal), pone en `entorno`
    los mismos valores para que kubectl y `aws eks get-token` lleguen a Floci.

    Devuelve las variables que agregó (vacío si ya estaban o si Floci nunca se creó aquí).
    """
    dir_floci = raiz / "infra" / "floci"
    if entorno.get("KUBECONFIG") or not (dir_floci / "kubeconfig").is_file():
        return []
    valores = {
        "KUBECONFIG": str(dir_floci / "kubeconfig"),
        "AWS_ENDPOINT_URL": "http://localhost:4566",
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_SHARED_CREDENTIALS_FILE": str(dir_floci / "credenciales"),
        "AWS_CONFIG_FILE": os.devnull,
        "AWS_PAGER": "",
    }
    agregadas = [k for k in valores if k not in entorno]
    for k in agregadas:
        entorno[k] = valores[k]
    return agregadas


@dataclass
class Kubectl:
    namespace: str = NAMESPACE
    ejecutor: Ejecutor = ejecutar

    def argumentos(self, *args: str) -> list[str]:
        return ["kubectl", "-n", self.namespace, *args]

    def texto(self, *args: str) -> str:
        return shlex.join(self.argumentos(*args))

    def correr(self, *args: str, espera_s: float = 60) -> subprocess.CompletedProcess[str]:
        return self.ejecutor(self.argumentos(*args), espera_s)

    def json(self, *args: str) -> dict[str, Any]:
        r = self.correr(*args, "-o", "json")
        if r.returncode != 0:
            raise RuntimeError((r.stderr.strip().splitlines() or ["kubectl falló"])[-1][:200])
        return json.loads(r.stdout)

    def disponible(self) -> str:
        """"" si kubectl llega al namespace; si no, el motivo."""
        try:
            r = self.correr("get", "deployment", "inventario", "-o", "name", espera_s=20)
        except FileNotFoundError:
            return "kubectl no está instalado en esta máquina"
        except subprocess.TimeoutExpired:
            return "kubectl no responde (¿Floci arriba? infra/floci/crear.sh)"
        if r.returncode != 0:
            detalle = (r.stderr.strip().splitlines() or ["sin detalle"])[-1][:160]
            return f"kubectl no llega a la API de Inventario en Floci ({detalle})"
        return ""

    def pods_api(self) -> list[dict[str, Any]]:
        return list(self.json("get", "pods", "-l", SELECTOR_API).get("items", []))

    @staticmethod
    def listo(pod: dict[str, Any]) -> bool:
        if pod.get("metadata", {}).get("deletionTimestamp"):
            return False
        condiciones = pod.get("status", {}).get("conditions", [])
        return any(c.get("type") == "Ready" and c.get("status") == "True" for c in condiciones)

    def pods_listos(self) -> list[str]:
        return sorted(p["metadata"]["name"] for p in self.pods_api() if self.listo(p))

    def endpoints_listos(self) -> int:
        slices = self.json("get", "endpointslices", "-l", "kubernetes.io/service-name=inventario")
        return sum(
            1
            for s in slices.get("items", [])
            for e in s.get("endpoints") or []
            if (e.get("conditions") or {}).get("ready", True)
        )

    def esperar_replicas(self, replicas: int, sin: str, espera_s: float = 120) -> list[str]:
        """Espera a que haya `replicas` pods Ready y ninguno se llame `sin` (el borrado)."""
        limite = time.monotonic() + espera_s
        listos: list[str] = []
        while time.monotonic() < limite:
            listos = self.pods_listos()
            if len(listos) >= replicas and sin not in listos:
                return listos
            time.sleep(2)
        return listos

    def variables_api(self, nombres: Sequence[str]) -> dict[str, str | None]:
        """Variables fijadas en el contenedor api del Deployment (None = la del ConfigMap)."""
        deploy = self.json("get", "deployment", "inventario")
        api = next(x for x in deploy["spec"]["template"]["spec"]["containers"] if x["name"] == "api")
        fijadas = {x["name"]: x.get("value") for x in api.get("env") or []}
        return {n: fijadas.get(n) for n in nombres}

    def _set_env(self, variables: dict[str, str | None]) -> list[str]:
        cambios = [f"{k}={v}" if v is not None else f"{k}-" for k, v in variables.items()]
        return ["set", "env", "deployment/inventario", "-c", "api", *cambios]

    def texto_reiniciar(self, variables: dict[str, str | None]) -> str:
        return (f"{self.texto(*self._set_env(variables))}\n"
                f"{self.texto('rollout', 'status', 'deployment/inventario')}")  # fmt: skip

    def reiniciar_api(self, variables: dict[str, str | None]) -> bool:
        """`kubectl set env` (las variables explícitas ganan al ConfigMap) y espera el rollout.

        None quita la variable explícita y vuelve el valor del ConfigMap inventario-config.
        """
        if self.correr(*self._set_env(variables)).returncode != 0:
            return False
        r = self.correr("rollout", "status", "deployment/inventario", "--timeout=240s", espera_s=260)
        return r.returncode == 0

    @contextmanager
    def _con_puerto(self, args: list[str], patron: str) -> Iterator[int]:
        """Lanza kubectl port-forward/proxy, lee el puerto local que eligió y lo cierra al final.

        La salida va a un archivo (no a un pipe): port-forward escribe una línea por conexión
        y un pipe sin leer se llenaría y lo bloquearía.
        """
        with tempfile.TemporaryFile("w+") as registro:
            proceso = subprocess.Popen(  # noqa: S603 - comando fijo
                args, stdout=registro, stderr=subprocess.STDOUT, text=True
            )
            try:
                puerto = None
                for _ in range(40):
                    registro.seek(0)
                    m = re.search(patron, registro.read())
                    if m:
                        puerto = int(m.group(1))
                        break
                    if proceso.poll() is not None:
                        break
                    time.sleep(0.25)
                if puerto is None:
                    registro.seek(0)
                    raise RuntimeError(f"{shlex.join(args)} no abrió: {registro.read().strip()[:200]}")
                yield puerto
            finally:
                proceso.terminate()
                try:
                    proceso.wait(5)
                except subprocess.TimeoutExpired:
                    proceso.kill()

    @contextmanager
    def port_forward(self, pod: str) -> Iterator[str]:
        """URL local que llega a ESE pod (no al Service): garantiza la réplica."""
        args = self.argumentos("port-forward", f"pod/{pod}", ":8080")
        with self._con_puerto(args, r"127\.0\.0\.1:(\d+)") as puerto:
            yield f"http://127.0.0.1:{puerto}"

    @contextmanager
    def proxy(self) -> Iterator[str]:
        """URL local del Service por `kubectl proxy`: cada petición va a una réplica Ready."""
        args = ["kubectl", "proxy", "--port=0"]
        with self._con_puerto(args, r"127\.0\.0\.1:(\d+)") as puerto:
            yield (
                f"http://127.0.0.1:{puerto}/api/v1/namespaces/{self.namespace}"
                "/services/inventario:8080/proxy"
            )


@dataclass
class PostgresFloci:
    """El PostgreSQL del StatefulSet de Floci, por `kubectl exec` (consultas de la demo)."""

    namespace: str = NAMESPACE
    pod: str = "postgres-0"
    disponible: bool = True
    motivo: str = ""

    def _args(self) -> list[str]:
        return ["kubectl", "-n", self.namespace, "exec", "-i", self.pod, "-c", "postgres", "--",
                "psql", "-U", "inventario", "-d", "inventario"]  # fmt: skip

    def texto_sql(self, consulta: str) -> str:
        return f"{shlex.join(self._args())} -c {shlex.quote(consulta)}"

    def sql(self, consulta: str) -> list[list[str]]:
        r = subprocess.run(  # noqa: S603 - comando fijo
            [*self._args(), "-tA", "-F", "|", "-v", "ON_ERROR_STOP=1"],
            input=consulta, capture_output=True, text=True, check=False, timeout=60,
        )  # fmt: skip
        if r.returncode != 0:
            raise RuntimeError(f"La consulta en Floci falló: {r.stderr.strip()[:200]}")
        return [linea.split("|") for linea in r.stdout.splitlines() if linea]
